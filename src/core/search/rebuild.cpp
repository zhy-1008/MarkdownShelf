#include "../domain/content.h"
#include "index.h"
#include <algorithm>
#include <chrono>
#include <utility>

namespace markdownshelf {
namespace {
using Id = std::int64_t;
using Code = LibraryErrorCode;
using Clock = std::chrono::steady_clock;

// 标志随调用栈释放。锁属于会话，另一个服务实例也无法启动第二次重建。
struct JobGuard {
    // 借用会话的任务标志，直到旧槽回收或异常清理结束。
    std::atomic<bool> &busy;
    // 并发或进度回调重入时立即拒绝。
    explicit JobGuard(std::atomic<bool> &flag) : busy(flag) {
        if (busy.exchange(true))
            throw LibraryError(Code::library_busy, "search.rebuilding");
    }
    // 异常退出后允许下一次任务重新申请。
    ~JobGuard() {
        busy.store(false);
    }
};

// 本轮扫描的不可变身份和上界，调用线程独占。
struct Plan {
    // 追补日志的唯一归属。
    std::string id;
    // 未建索引时为空。
    std::optional<std::string> old;
    // 当前轮唯一允许填充或清理的槽。
    std::string slot;
    // 初始最大文档 ID，之后的新建只需追补。
    Id upper;
    // 初始待扫活跃行数，后续变化不改变分母。
    Id total;
};

// 同一读快照准备好一行四列值。删除记录只保留身份与版本。
struct Projection {
    // 文档内部 rowid。
    Id id;
    // 追补时捕获的变更版本，初扫为零。
    Id epoch;
    // 空标题表示文档已被删除或回收。
    std::optional<std::string> title;
    // LF 原始正文。
    std::string body;
    // 带边界的完整路径。
    std::string path;
    // 带边界的有序标签。
    std::string tags;
};

// 对照当前活跃文档逐个验证 ID 集合，避免行数相同却遗漏某篇。
bool balanced(db::Connection &db, const std::string &table) {
    auto row = db.prepare(
        "SELECT (SELECT count(*) FROM documents WHERE deleted_at IS NULL)=(SELECT count(*) FROM " +
        table + ") AND NOT EXISTS(SELECT rowid FROM " + table +
        " EXCEPT SELECT id FROM documents WHERE deleted_at IS NULL)");
    return row.step() && row.column_int64(0) == 1;
}

// 只回收固定名称的 FTS 虚表，遇到同名普通表时保留并报错。
void drop(db::Connection &db, const std::string &slot) {
    auto name = search::table_name(slot);
    auto schema = db.prepare("SELECT sql FROM sqlite_schema WHERE name=?");
    schema.bind_text(1, name);
    if (!schema.step())
        return;
    const auto sql = schema.column_text(0).value_or("");
    if (sql.rfind("CREATE VIRTUAL TABLE ", 0) != 0 || sql.find("USING fts5(") == std::string::npos)
        throw LibraryError(Code::integrity_failed, "search.invalid_table");
    schema.step();
    db.execute("DROP TABLE " + name);
}

// 取得独占任务标志之后，历史标记只可能来自上一次中断。一次事务重置非活动槽和日志。
Plan begin_job(db::Connection &db) {
    auto start =
        db.prepare("SELECT active_fts_slot,(SELECT coalesce(max(id),0) FROM documents),"
                   "(SELECT count(*) FROM documents WHERE deleted_at IS NULL) FROM library_meta");
    if (!start.step())
        throw LibraryError(Code::integrity_failed, "library.invalid_metadata");
    auto old = start.column_text(0);
    Plan plan{detail::make_uuid(), old, old == "a" ? "b" : "a", start.column_int64(1).value(),
              start.column_int64(2).value()};
    start.step();
    drop(db, plan.slot);
    search::create_slot(db, plan.slot);
    db.execute("DELETE FROM search_rebuild_changes; DELETE FROM search_rebuild");
    auto mark = db.prepare("INSERT INTO search_rebuild VALUES(1,?)");
    mark.bind_text(1, plan.id);
    mark.step();
    return plan;
}

// 每次写入前验证任务和旧槽身份，外部状态异常时不能覆盖当前活动表。
void require_job(db::Connection &db, const Plan &plan) {
    auto state = db.prepare(
        "SELECT active_fts_slot,(SELECT rebuild_id FROM search_rebuild) FROM library_meta");
    if (!state.step() || state.column_text(0) != plan.old || state.column_text(1) != plan.id)
        throw LibraryError(Code::integrity_failed, "search.stale_job");
}

// 以 ID 继续扫描或按待追补行读取。每批至多 128 行，正文累计达 2 MiB 就交付，单篇不截断。
std::vector<Projection> prepare_batch(db::Connection &db, const Plan &plan, Id after, bool replay) {
    std::string sql = replay ? "SELECT r.document_id,r.change_epoch," : "SELECT d.id,0,";
    sql += "d.title,d.body_md," + search::metadata_sql(true);
    sql += replay ? " FROM search_rebuild_changes r LEFT JOIN documents d ON d.id=r.document_id "
                    "AND d.deleted_at IS NULL WHERE r.rebuild_id=? ORDER BY r.document_id LIMIT 128"
                  : " FROM documents d WHERE d.id>? AND d.id<=? AND d.deleted_at IS NULL ORDER BY "
                    "d.id LIMIT 128";
    auto rows = db.prepare(sql);
    if (replay)
        rows.bind_text(1, plan.id);
    else {
        rows.bind_int64(1, after);
        rows.bind_int64(2, plan.upper);
    }
    std::vector<Projection> batch;
    std::size_t bytes = 0;
    while (bytes < 2 * 1024 * 1024 && rows.step()) {
        auto body = rows.column_text(3).value_or("");
        bytes += body.size();
        batch.push_back({rows.column_int64(0).value(), rows.column_int64(1).value(),
                         rows.column_text(2), std::move(body), rows.column_text(4).value(),
                         rows.column_text(5).value()});
    }
    return batch;
}

// 追补先清理旧投影，再按读到的版本有条件销账。期间更新的更高版本将留给下一轮。
void write_batch(db::Connection &db, const Plan &plan, const std::vector<Projection> &batch,
                 bool replay) {
    require_job(db, plan);
    const auto table = search::table_name(plan.slot);
    auto remove = db.prepare("DELETE FROM " + table + " WHERE rowid=?");
    auto insert = db.prepare("INSERT INTO " + table +
                             "(rowid,title,body,category_path,tag_names) VALUES(?,?,?,?,?)");
    auto clear = db.prepare("DELETE FROM search_rebuild_changes WHERE rebuild_id=? AND "
                            "document_id=? AND change_epoch=?");
    for (const auto &row : batch) {
        if (replay) {
            remove.bind_int64(1, row.id);
            remove.step();
            remove.reset();
        }
        if (row.title) {
            insert.bind_int64(1, row.id);
            insert.bind_text(2, *row.title);
            insert.bind_text(3, row.body);
            insert.bind_text(4, row.path);
            insert.bind_text(5, row.tags);
            insert.step();
            insert.reset();
        }
        if (replay) {
            clear.bind_text(1, plan.id);
            clear.bind_int64(2, row.id);
            clear.bind_int64(3, row.epoch);
            clear.step();
            clear.reset();
        }
    }
}

// 同一写事务检查影子数据和 FTS 倒排完整性。漂移时返回空值要求重新追补。
std::optional<Id> verify(db::Connection &db, const Plan &plan, Id expected) {
    require_job(db, plan);
    auto check = db.prepare("SELECT count(*) FROM documents WHERE deleted_at IS NULL");
    auto dirty = db.prepare("SELECT 1 FROM search_rebuild_changes LIMIT 1");
    if (dirty.step() || detail::epoch(db) != expected)
        return {};
    const auto table = search::table_name(plan.slot);
    if (!balanced(db, table) || !check.step())
        throw LibraryError(Code::integrity_failed, "search.incomplete");
    db.execute("INSERT INTO " + table + "(" + table + ") VALUES('integrity-check')");
    return check.column_int64(0).value();
}

// 不可取消边界内原子提交版本、槽、作业结束和结果失效。
Id publish(db::Connection &db, const Plan &plan) {
    auto update = db.prepare("UPDATE library_meta SET active_fts_slot=?,search_index_version=?");
    update.bind_text(1, plan.slot);
    update.bind_int64(2, search::version);
    update.step();
    db.execute("DELETE FROM search_rebuild");
    return detail::changed(db);
}

// 中断只删除本轮影子和日志。若连接已关闭或磁盘仍不可写，持久标记供下次打开恢复。
void abandon(LibrarySession &session, const Plan &plan) noexcept try {
    detail::SessionAccess::run(
        session, true,
        // 确认仍是本轮未发布作业。
        [&](db::Connection &db) {
            require_job(db, plan);
            drop(db, plan.slot);
            db.execute("DELETE FROM search_rebuild_changes; DELETE FROM search_rebuild");
        });
} catch (...) {
    // 保留最初错误，下一次重建从头建立非活动槽。
}
} // namespace

// 打开后的后台检查覆盖首建、版本升级和未完成作业，不在 UI 线程跑全表校验。
bool Search::needs_rebuild() {
    return detail::transact(
        session_, false,
        // 验证当前活动表存在且覆盖全部活跃文档，持久任务标记要求重启扫描。
        [](db::Connection &db) {
            auto row =
                db.prepare("SELECT active_fts_slot,search_index_version,EXISTS(SELECT 1 "
                           "FROM search_rebuild) OR EXISTS(SELECT 1 FROM search_rebuild_changes)"
                           " FROM library_meta");
            if (!row.step() || !row.column_text(0) || row.column_int64(1) != search::version)
                return true;
            const auto table = search::table_name(row.column_text(0).value());
            auto schema =
                db.prepare("SELECT 1 FROM sqlite_schema WHERE name=? AND instr(sql,'shelf_v1')>0");
            schema.bind_text(1, table);
            return !schema.step() || !balanced(db, table) || row.column_int64(2) == 1;
        });
}

// 分离只读投影准备和短写批次，进度回调不持有会话锁、事务或 SQLite 句柄。
IndexRebuildReport Search::rebuild(CancelToken *cancel_token,
                                   const std::function<void(IndexProgress)> &progress_sink) {
    JobGuard guard(session_.rebuilding_);
    CancelToken local;
    auto &token = cancel_token ? *cancel_token : local;
    token.check();
    if (token.publishing())
        throw LibraryError(Code::invalid_input, "search.used_token");
    auto plan = detail::transact(session_, true, begin_job);
    IndexRebuildReport report{plan.slot, search::version, 0, 0, 0, 0, false};
    try {
        Id after = 0, done = 0;
        bool replay = false;
        if (progress_sink)
            progress_sink({IndexPhase::scan, 0, plan.total});
        for (;;) {
            token.check();
            Id observed = 0;
            auto batch = detail::transact(session_, false,
                                          // 空批次也记录版本，防止检查和发布之间遗漏并发写入。
                                          [&](db::Connection &db) {
                                              observed = detail::epoch(db);
                                              return prepare_batch(db, plan, after, replay);
                                          });
            token.check();
            if (!batch.empty()) {
                detail::SessionAccess::run(
                    session_, true,
                    // 影子批次不更新内容版本，也不递归生成追补。
                    [&](db::Connection &db) { write_batch(db, plan, batch, replay); });
                const auto count = static_cast<Id>(batch.size());
                if (replay) {
                    report.replayed += count;
                    if (progress_sink)
                        progress_sink({IndexPhase::catch_up, report.replayed, {}});
                } else {
                    done += count;
                    after = batch.back().id;
                    if (progress_sink)
                        progress_sink(
                            {IndexPhase::scan, done,
                             done <= plan.total ? std::optional<Id>(plan.total) : std::nullopt});
                }
                continue;
            }
            if (!replay) {
                replay = true;
                continue;
            }
            if (progress_sink)
                progress_sink({IndexPhase::verify, 0, {}});
            token.check();
            auto start = Clock::now();
            bool published = detail::transact(
                session_, true,
                // 最后在串行写屏障内检查版本和日志，取消和发布仅能有一方接管令牌。
                [&](db::Connection &db) {
                    start = Clock::now();
                    token.check();
                    auto count = verify(db, plan, observed);
                    if (!count)
                        return false;
                    auto running = CancelToken::State::running;
                    if (!token.state_.compare_exchange_strong(running,
                                                              CancelToken::State::publishing)) {
                        token.check();
                        throw LibraryError(Code::invalid_input, "search.used_token");
                    }
                    report.documents = *count;
                    report.content_epoch = publish(db, plan);
                    return true;
                });
            if (published) {
                report.publish_ms =
                    std::chrono::duration<double, std::milli>(Clock::now() - start).count();
                break;
            }
        }
    } catch (...) {
        abandon(session_, plan);
        throw;
    }
    if (plan.old) {
        try {
            const std::unique_lock drain(session_.readers_);
            detail::SessionAccess::run(session_, true,
                                       // 旧读快照退出后才回收，清理失败不把已提交的发布报告成失败。
                                       [&](db::Connection &db) { drop(db, *plan.old); });
        } catch (...) {
            report.cleanup_pending = true;
        }
    }
    return report;
}
} // namespace markdownshelf
