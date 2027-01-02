#pragma once

#include "markdownshelf/documents.h"
#include "markdownshelf/sqlite.h"

#include <functional>
#include <set>

namespace markdownshelf::detail {

// 无状态的内部入口，在会话锁内为当前线程建立短连接和事务。
struct SessionAccess {
    // 写事务串行，读取可并行，失效会话拒绝访问，SQLite 异常转换为稳定库错误。
    static void run(LibrarySession &session, bool write,
                    const std::function<void(db::Connection &)> &operation);
};

// 返回业务值前完成提交，任何异常均由事务析构路径回滚。
template <class Operation> auto transact(LibrarySession &session, bool write, Operation operation) {
    using Result = std::invoke_result_t<Operation, db::Connection &>;
    std::optional<Result> result;
    SessionAccess::run(session, write,
                       // 回调在本线程同步执行，结果不借用连接。
                       [&](db::Connection &connection) { result.emplace(operation(connection)); });
    return std::move(result.value());
}

// 检查规范 UUID，失败抛出 InvalidInput。
void check_uuid(const std::string &uuid);
// 生成实体标识，系统失败时抛出 IoError。
std::string make_uuid();
// 清理 Unicode 首尾空白，拒绝非法编码和空名。
std::string display_name(std::string_view input);
// 对合法名称执行 NFC、无区域大小写折叠、NFC。
std::string name_key(const std::string &name);
// 按原始字节计算十六进制摘要，借用缓冲至平台调用结束。
std::string digest(std::string &text);
// 验证正文 UTF-8 并将换行规范化为 LF。
void normalize(std::string &text);
// 返回按可见码点截断的 Markdown 纯文本摘要。
std::string excerpt(const std::string &text);
// 在写事务内确保版本、图片及三种保留关系同时可用。
void ensure_assets(db::Connection &db);
// 在导出读快照中核验资源归属，返回受控的文件名和已校验的字节。
std::pair<std::string, std::string> export_asset(db::Connection &db, const LibraryInfo &info,
                                                 const std::string &uuid);
// 校验字段和方向，将字段转换为受信任的列名。
std::string sort_column(const SortSpec &sort);
// 从当前事务取得库默认排序，避免搜索另起读快照。
SortSpec default_sort(db::Connection &db);
// 书架和搜索共用同一组摘要列与联接，按 d.id 装配标签。
extern const std::string columns;
// 摘要查询的文档与可空分类来源。
extern const std::string source;
// 读取位于当前行的字段并附上同一快照的标签。
DocumentSummary summary(db::Connection &db, db::Statement &row);
// 校验范围和标签，生成绑定过滤 SQL，返回标签主键数组和规范条件签名。
std::string list_filter(db::Connection &db, const ListQuery &query, std::string &ids,
                        std::string &signature);
// 在正文事务内记下已确认序号，清理同源旧草稿并保留后续编辑。
void acknowledge_draft(db::Connection &db, std::int64_t id, const EditToken &token,
                       std::int64_t revision);
// 按令牌在调用者的事务内读取草稿正文和基础版本，令牌失效时抛出冲突。
std::pair<std::string, std::int64_t> draft_body(db::Connection &db, const std::string &uuid,
                                                const EditToken &token);
// 解析真实 Markdown 图片，按编辑会话及凭据接受暂存文件，关系与所属正文一起提交。
void link_assets(db::Connection &db, const LibraryInfo &info, std::int64_t id, bool draft,
                 const std::string &text, const EditToken &token,
                 const std::vector<std::string> &leases);
// 读取当前事务快照的结果版本。
std::int64_t epoch(db::Connection &connection);
// 若调用方捕获了选择或预览版本，在当前事务内拒绝已经漂移的范围。
void check_epoch(db::Connection &connection, std::optional<std::int64_t> expected);
// 当前写事务内批量预检使用的行快照，主键和状态不得跨事务复用。
struct ActiveDocument {
    // 本库内联接与写入所用的整数主键。
    std::int64_t id;
    // 结果清单中对应的规范 UUID。
    std::string uuid;
    // 写入前的收藏状态，用于跳过重复设置。
    bool favorite;
    // 移动前的归属，空值指未分类。
    std::optional<std::int64_t> category_id;
};
// 按去重后的 UUID 顺序解析全部活跃文档，空集、失效或回收站成员均报错。
std::vector<ActiveDocument> active_documents(db::Connection &connection,
                                             const std::set<std::string> &uuids);
// 查询指定分类或标签的内部主键，失效 UUID 抛出 NotFound。
std::int64_t entity_id(db::Connection &connection, const std::string &uuid, bool category);
// 在写事务内更新受影响文档的活动投影、重建追补及结果版本。
std::int64_t changed(db::Connection &connection, const std::vector<std::int64_t> &ids = {});

} // namespace markdownshelf::detail
