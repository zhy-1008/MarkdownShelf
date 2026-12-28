#include "markdownshelf/taxonomy.h"

#include "content.h"

#include <algorithm>

namespace markdownshelf {
namespace {

using Id = std::int64_t;
using Parent = std::optional<Id>;
using Code = LibraryErrorCode;
using db::Connection;

// 父层为空表示顶级。所有同级查询都使用 IS 比较以覆盖 NULL。
void bind_parent(db::Statement &query, int index, Parent parent) {
    if (parent) {
        query.bind_int64(index, *parent);
    } else {
        query.bind_null(index);
    }
}

// 根据外部标识验证父节点仍在库中。
Parent resolve_parent(Connection &db, const std::optional<std::string> &uuid) {
    return uuid ? Parent{detail::entity_id(db, *uuid, true)} : std::nullopt;
}

// 输出直接父 UUID，外部调用不持有内部整数键。
CategorySummary read_node(db::Statement &row) {
    return {row.column_text(0).value(), row.column_text(1).value(), row.column_text(2),
            row.column_int64(3).value()};
}

// 在写事务中定位当前节点，读取原父层和稳定位置。
CategorySummary node(Connection &db, Id id) {
    auto row = db.prepare("SELECT c.uuid,c.name,p.uuid,c.position FROM categories c "
                          "LEFT JOIN categories p ON p.id=c.parent_id WHERE c.id=?");
    row.bind_int64(1, id);
    if (!row.step()) {
        throw LibraryError(Code::not_found, "category.not_found");
    }
    return read_node(row);
}

// 先检查同级唯一性，数据库的根级与非根级唯一索引提供最后保护。
void check_name(Connection &db, Parent parent, const std::string &key, Id except = 0) {
    auto query =
        db.prepare("SELECT 1 FROM categories WHERE parent_id IS ? AND name_key=? AND id<>?");
    bind_parent(query, 1, parent);
    query.bind_text(2, key);
    query.bind_int64(3, except);
    if (query.step()) {
        throw LibraryError(Code::invalid_input, "category.name_conflict");
    }
}

// 取同级的原有顺序，移动时可先移出指定节点，便于用最终位置插入。
std::vector<Id> siblings(Connection &db, Parent parent, Id except = 0) {
    auto query =
        db.prepare("SELECT id FROM categories WHERE parent_id IS ? AND id<>? ORDER BY position,id");
    bind_parent(query, 1, parent);
    query.bind_int64(2, except);
    std::vector<Id> result;
    while (query.step()) {
        result.push_back(query.column_int64(0).value());
    }
    return result;
}

// 将目标层重排为无间隙的连续序号，未改变的兄弟不产生写入。
void reorder(Connection &db, Parent parent, const std::vector<Id> &ids) {
    auto update = db.prepare("UPDATE categories SET parent_id=?1,position=?2 WHERE id=?3 "
                             "AND (parent_id IS NOT ?1 OR position<>?2)");
    Id position = 0;
    for (auto id : ids) {
        bind_parent(update, 1, parent);
        update.bind_int64(2, position++);
        update.bind_int64(3, id);
        update.step();
        update.reset();
    }
}

// 所有树操作使用去重递归集合，异常环路不会无限展开。
constexpr auto subtree =
    "WITH RECURSIVE tree(id) AS (SELECT ?1 UNION SELECT c.id FROM categories c "
    "JOIN tree t ON c.parent_id=t.id) ";

// 在变更前取得完整文档集合，包含回收站，后续投影按最终活跃状态写入。
std::vector<Id> affected(Connection &db, Id id) {
    auto query =
        db.prepare(std::string(subtree) + "SELECT id FROM documents WHERE category_id IN tree");
    query.bind_int64(1, id);
    std::vector<Id> result;
    while (query.step()) {
        result.push_back(query.column_int64(0).value());
    }
    return result;
}

// 删除前把直接子节点与最终父层比较，排除将被删除的节点本身。
CategoryDeleteResult preview(Connection &db, const CategorySummary &item, Id id, Parent parent,
                             std::size_t count) {
    auto totals = db.prepare("SELECT (SELECT count(*) FROM documents WHERE category_id=?1),"
                             "(SELECT count(*) FROM categories WHERE parent_id=?1)");
    totals.bind_int64(1, id);
    totals.step();
    CategoryDeleteResult result{item.uuid,
                                totals.column_int64(0).value(),
                                totals.column_int64(1).value(),
                                static_cast<Id>(count),
                                {},
                                detail::epoch(db)};
    auto conflicts =
        db.prepare("SELECT child.name FROM categories child JOIN categories sibling "
                   "ON child.name_key=sibling.name_key WHERE child.parent_id=?1 "
                   "AND sibling.parent_id IS ?2 AND sibling.id<>?1 ORDER BY child.position");
    conflicts.bind_int64(1, id);
    bind_parent(conflicts, 2, parent);
    while (conflicts.step()) {
        result.conflicts.push_back(conflicts.column_text(0).value());
    }
    return result;
}

} // namespace

// 按层返回全部节点，先按父节点分组，同层同父按用户的拖放顺序排列。
std::vector<CategorySummary> Taxonomy::list_categories() {
    return detail::transact(
        session_, false,
        // 从根节点开始遍历，结果规模不符代表有不可达节点。
        [](Connection &db) {
            auto query = db.prepare(
                "WITH RECURSIVE tree(id,depth) AS ("
                "SELECT id,0 FROM categories WHERE parent_id IS NULL UNION ALL "
                "SELECT c.id,t.depth+1 FROM categories c JOIN tree t ON c.parent_id=t.id) "
                "SELECT c.uuid,c.name,p.uuid,c.position FROM tree t JOIN categories c ON c.id=t.id "
                "LEFT JOIN categories p ON p.id=c.parent_id ORDER BY "
                "t.depth,c.parent_id,c.position,c.id");
            std::vector<CategorySummary> result;
            while (query.step()) {
                result.push_back(read_node(query));
            }
            auto total = db.prepare("SELECT count(*) FROM categories");
            total.step();
            if (total.column_int64(0) != static_cast<Id>(result.size())) {
                throw LibraryError(Code::integrity_failed, "category.invalid_tree");
            }
            return result;
        });
}

// 验证父层存在及名称唯一，按当前兄弟数追加到末尾。
CategorySummary Taxonomy::create_category(std::string name,
                                          std::optional<std::string> parent_uuid) {
    name = detail::display_name(name);
    const auto key = detail::name_key(name);
    const auto uuid = detail::make_uuid();
    return detail::transact(
        session_, true,
        // 写事务保护位置计算与插入，返回数据库实际记录。
        [&](Connection &db) {
            auto parent = resolve_parent(db, parent_uuid);
            check_name(db, parent, key);
            auto add = db.prepare(
                "INSERT INTO categories(uuid,name,name_key,parent_id,position) "
                "VALUES(?1,?2,?3,?4,(SELECT count(*) FROM categories WHERE parent_id IS ?4))");
            add.bind_text(1, uuid);
            add.bind_text(2, name);
            add.bind_text(3, key);
            bind_parent(add, 4, parent);
            add.step();
            detail::changed(db);
            return node(db, detail::entity_id(db, uuid, true));
        });
}

// 改名保留 UUID 与位置，刷新子树路径，不触碰正文修订。
CategorySummary Taxonomy::rename_category(std::string uuid, std::string new_name) {
    new_name = detail::display_name(new_name);
    const auto key = detail::name_key(new_name);
    return detail::transact(
        session_, true,
        // 唯一性检查排除自身，允许只改大小写。
        [&](Connection &db) {
            const auto id = detail::entity_id(db, uuid, true);
            check_name(db, resolve_parent(db, node(db, id).parent_uuid), key, id);
            auto rename = db.prepare("UPDATE categories SET name=?,name_key=? WHERE id=?");
            rename.bind_text(1, new_name);
            rename.bind_text(2, key);
            rename.bind_int64(3, id);
            rename.step();
            detail::changed(db, affected(db, id));
            return node(db, id);
        });
}

// 先从旧层逻辑移走，再按最终位置插入目标层，跨层时两边都重排。
void Taxonomy::move_category(std::string uuid, std::optional<std::string> parent_uuid,
                             Id position) {
    detail::SessionAccess::run(
        session_, true,
        // 先验证目标层和环路，拒绝任何越界移动。
        [&](Connection &db) {
            const auto id = detail::entity_id(db, uuid, true);
            auto item = node(db, id);
            auto before = resolve_parent(db, item.parent_uuid);
            auto after = resolve_parent(db, parent_uuid);
            if (after) {
                auto cycle = db.prepare(std::string(subtree) + "SELECT 1 FROM tree WHERE id=?2");
                cycle.bind_int64(1, id);
                cycle.bind_int64(2, *after);
                if (cycle.step()) {
                    throw LibraryError(Code::invalid_input, "category.cycle");
                }
            }
            check_name(db, after, detail::name_key(item.name), id);
            auto destination = siblings(db, after, id);
            if (position < 0 || static_cast<std::size_t>(position) > destination.size()) {
                throw LibraryError(Code::invalid_input, "category.position");
            }
            destination.insert(destination.begin() + position, id);
            if (before != after) {
                reorder(db, before, siblings(db, before, id));
            }
            reorder(db, after, destination);
            detail::changed(db, before == after ? std::vector<Id>{} : affected(db, id));
        });
}

// 预览无写入，返回当前受影响的直接文档、子节点和整个子树的数量。
CategoryDeleteResult Taxonomy::preview_delete_category(std::string uuid) {
    return detail::transact(session_, false,
                            // 预览只代表当前快照，删除时必须再次检查。
                            [&](Connection &db) {
                                auto id = detail::entity_id(db, uuid, true);
                                auto item = node(db, id);
                                return preview(db, item, id, resolve_parent(db, item.parent_uuid),
                                               affected(db, id).size());
                            });
}

// 删除目标后由外键置空直接文档分类，延迟父外键校验使同名子节点可以顶替目标。
CategoryDeleteResult Taxonomy::delete_category(std::string uuid) {
    return detail::transact(
        session_, true,
        // 删除前保存文档集合及子节点顺序，提升时用子序列原位替换目标。
        [&](Connection &db) {
            auto id = detail::entity_id(db, uuid, true);
            auto item = node(db, id);
            auto parent = resolve_parent(db, item.parent_uuid);
            auto documents = affected(db, id);
            auto result = preview(db, item, id, parent, documents.size());
            if (!result.conflicts.empty()) {
                throw LibraryError(Code::invalid_input, "category.promotion_conflict");
            }
            auto children = siblings(db, id);
            auto order = siblings(db, parent);
            auto it = std::find(order.begin(), order.end(), id);
            if (it == order.end()) {
                throw LibraryError(Code::integrity_failed, "category.invalid_tree");
            }
            it = order.erase(it);
            order.insert(it, children.begin(), children.end());
            auto remove = db.prepare("DELETE FROM categories WHERE id=?");
            remove.bind_int64(1, id);
            remove.step();
            reorder(db, parent, order);
            auto clean = db.prepare("UPDATE library_settings SET settings=json_remove(settings,?) "
                                    "WHERE singleton=1 AND version=1 RETURNING singleton");
            clean.bind_text(1, "$.category_sort_by_uuid." + uuid);
            if (!clean.step()) {
                throw LibraryError(Code::unsupported_format, "settings.version");
            }
            clean.step();
            result.content_epoch = detail::changed(db, documents);
            return result;
        });
}

} // namespace markdownshelf
