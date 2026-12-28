#pragma once

#include "markdownshelf/documents.h"
#include "markdownshelf/sqlite.h"

#include <functional>
#include <set>

namespace markdownshelf::detail {

// 无状态的内部入口，在会话锁内为当前线程建立短连接和事务。
struct SessionAccess {
    // 串行执行同步操作，失效会话拒绝访问，SQLite 异常转换为稳定库错误。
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
// 校验字段和方向，将字段转换为受信任的列名。
std::string sort_column(const SortSpec &sort);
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
};
// 按去重后的 UUID 顺序解析全部活跃文档，空集、失效或回收站成员均报错。
std::vector<ActiveDocument> active_documents(db::Connection &connection,
                                             const std::set<std::string> &uuids);
// 查询指定分类或标签的内部主键，失效 UUID 抛出 NotFound。
std::int64_t entity_id(db::Connection &connection, const std::string &uuid, bool category);
// 在写事务内更新受影响文档的活动投影、重建追补及结果版本。
std::int64_t changed(db::Connection &connection, const std::vector<std::int64_t> &ids = {});

} // namespace markdownshelf::detail
