#include "markdownshelf/taxonomy.h"

#include "content.h"

namespace markdownshelf {
namespace {

// 仅从已校验的 UUID 构造路径。空标识指向库默认配置。
std::string setting_path(db::Connection &db, const std::optional<std::string> &uuid) {
    if (!uuid) {
        return "$.default_shelf_sort";
    }
    detail::entity_id(db, *uuid, true);
    return "$.category_sort_by_uuid." + *uuid;
}

// 缺少分类键时继承库默认，缺少库默认时使用最近修改降序，拒绝未知配置版本。
SortSpec read_sort(db::Connection &db, const std::string &path) {
    auto query = db.prepare(
        "WITH chosen(value) AS (SELECT coalesce(json_extract(settings,?1),"
        "json_extract(settings,'$.default_shelf_sort')) FROM library_settings WHERE version=1) "
        "SELECT json_extract(value,'$.field'),json_extract(value,'$.direction'),value IS NULL FROM "
        "chosen");
    query.bind_text(1, path);
    if (!query.step()) {
        throw LibraryError(LibraryErrorCode::unsupported_format, "settings.version");
    }
    if (query.column_int64(2) == 1) {
        return {};
    }
    SortSpec sort{query.column_text(0).value_or(""), query.column_text(1).value_or("")};
    detail::sort_column(sort);
    return sort;
}

// 只修改指定 JSON 路径，读回验证持久值，防止原映射类型错误导致写入被忽略。
SortSpec write_sort(db::Connection &db, const std::optional<std::string> &uuid,
                    const SortSpec &sort) {
    detail::sort_column(sort);
    const auto path = setting_path(db, uuid);
    auto update = db.prepare(
        "UPDATE library_settings SET settings=json_set(settings,?1,"
        "json_object('field',?2,'direction',?3)) WHERE version=1 RETURNING json_type(settings,?1)");
    update.bind_text(1, path);
    update.bind_text(2, sort.field);
    update.bind_text(3, sort.direction);
    if (!update.step() || update.column_text(0) != "object") {
        throw LibraryError(LibraryErrorCode::unsupported_format, "settings.invalid");
    }
    update.step();
    auto saved = read_sort(db, path);
    if (saved.field != sort.field || saved.direction != sort.direction) {
        throw LibraryError(LibraryErrorCode::integrity_failed, "settings.write_failed");
    }
    detail::changed(db);
    return saved;
}

} // namespace

// 无关键词搜索使用库级默认，不读取实际分类的独立偏好。
SortSpec detail::default_sort(db::Connection &db) {
    return read_sort(db, "$.default_shelf_sort");
}

// 仅返回受支持的视图版本，避免把新版本当作空状态写回。
std::string LibrarySettings::get_shelf_state() {
    return detail::transact(
        session_, false,
        // 旧库无此字段，使用空对象让窗口决定全局初始视图。
        [](db::Connection &db) {
            auto read = db.prepare(
                "SELECT coalesce(json_extract(settings,'$.shelf'),'{}') FROM library_settings "
                "WHERE version=1 AND (json_type(settings,'$.shelf') IS NULL OR "
                "json_extract(settings,'$.shelf.version')=1)");
            if (!read.step()) {
                throw LibraryError(LibraryErrorCode::unsupported_format, "settings.version");
            }
            return read.column_text(0).value();
        });
}

// 仅合并独立的书架字段，避免覆盖分类排序，布局变化不影响内容查询。
void LibrarySettings::set_shelf_state(std::string state) {
    if (state.size() > 65536) {
        throw LibraryError(LibraryErrorCode::invalid_input, "settings.size");
    }
    detail::transact(
        session_, true,
        // 先校验绑定文本再交给 JSON 函数，错误状态不改变旧值。
        [&](db::Connection &db) {
            auto check = db.prepare(
                "SELECT CASE WHEN json_valid(?1) THEN json_type(?1,'$.version')='integer' "
                "AND json_extract(?1,'$.version')=1 AND json_extract(?1,'$.view') "
                "IN ('grid','list') ELSE 0 END");
            check.bind_text(1, state);
            if (!check.step() || check.column_int64(0) != 1) {
                throw LibraryError(LibraryErrorCode::invalid_input, "settings.shelf");
            }
            auto write = db.prepare(
                "UPDATE library_settings SET settings=json_set(settings,'$.shelf',json(?1)) "
                "WHERE version=1 AND json_type(settings)='object' AND "
                "(json_type(settings,'$.shelf') IS NULL OR "
                "json_extract(settings,'$.shelf.version')=1) "
                "RETURNING singleton");
            write.bind_text(1, state);
            if (!write.step()) {
                throw LibraryError(LibraryErrorCode::unsupported_format, "settings.version");
            }
            return write.step();
        });
}

// 工作区为可选的独立布局数据；现有库首次读取不需要更改表结构。
std::string LibrarySettings::get_workspace_state() {
    return detail::transact(
        session_, false,
        // 仅在工作区已保存时读取，未知版本不能用空值覆盖。
        [](db::Connection &db) {
            auto exists = db.prepare(
                "SELECT 1 FROM sqlite_schema WHERE type='table' AND name='workspace_state'");
            if (!exists.step()) {
                return std::string("{}");
            }
            auto row = db.prepare("SELECT state FROM workspace_state WHERE singleton=1 AND "
                                  "version=1 AND json_extract(state,'$.version')=1");
            if (!row.step()) {
                throw LibraryError(LibraryErrorCode::unsupported_format, "workspace.version");
            }
            return row.column_text(0).value();
        });
}

// 布局按自身版本管理，首次发布时建表，写入或版本校验失败均回滚。
void LibrarySettings::set_workspace_state(std::string state) {
    if (state.size() > 4 * 1024 * 1024) {
        throw LibraryError(LibraryErrorCode::invalid_input, "workspace.size");
    }
    detail::transact(
        session_, true,
        // 只接受对象、版本和有序标签数组，禁止覆盖未来版本的布局。
        [&](db::Connection &db) {
            auto check = db.prepare(
                "SELECT CASE WHEN json_valid(?1) THEN json_type(?1,'$.version')='integer' "
                "AND json_extract(?1,'$.version')=1 AND json_type(?1,'$.tabs')='array' ELSE 0 END");
            check.bind_text(1, state);
            if (!check.step() || check.column_int64(0) != 1) {
                throw LibraryError(LibraryErrorCode::invalid_input, "workspace.invalid");
            }
            db.execute(
                "CREATE TABLE IF NOT EXISTS workspace_state (singleton INTEGER PRIMARY KEY "
                "CHECK(singleton=1), "
                "version INTEGER NOT NULL, state TEXT NOT NULL CHECK(json_valid(state))) STRICT");
            auto write =
                db.prepare("INSERT INTO workspace_state VALUES(1,1,?1) ON CONFLICT(singleton) "
                           "DO UPDATE SET state=excluded.state WHERE version=1 AND "
                           "json_extract(state,'$.version')=1 RETURNING singleton");
            write.bind_text(1, state);
            if (!write.step()) {
                throw LibraryError(LibraryErrorCode::unsupported_format, "workspace.version");
            }
            return write.step();
        });
}

// 读操作不物化继承值，后续库默认修改仍对该分类生效。
SortSpec LibrarySettings::get_shelf_sort(std::optional<std::string> category_uuid) {
    return detail::transact(
        session_, false,
        // 在同一快照确认分类存在及有效值。
        [&](db::Connection &db) { return read_sort(db, setting_path(db, category_uuid)); });
}

// 只对实际分类设置独立偏好，空字符串不会退化成默认作用域。
SortSpec LibrarySettings::set_category_sort(std::string category_uuid, SortSpec sort) {
    return detail::transact(
        session_, true,
        // 在写队列内检查分类仍存在。
        [&](db::Connection &db) { return write_sort(db, category_uuid, sort); });
}

// 库级配置只影响没有独立偏好的分类。
SortSpec LibrarySettings::set_default_sort(SortSpec sort) {
    return detail::transact(session_, true,
                            // 不向任意实际分类写入设置。
                            [&](db::Connection &db) { return write_sort(db, std::nullopt, sort); });
}

} // namespace markdownshelf
