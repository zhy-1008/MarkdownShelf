#include "content_fixture.h"
#include "markdownshelf/taxonomy.h"

#if defined(_MSC_VER) && !defined(__clang__)
// 仅屏蔽 GoogleTest 断言宏中的常量比较误报。
#pragma warning(push)
#pragma warning(disable : 6326)
#endif

namespace markdownshelf::tests {

// 独立偏好绑定 UUID，改名、跨层移动和改变库默认不影响覆盖项。
TEST_F(ContentTest, KeepsCategorySortAndRejectsCycles) {
    Taxonomy tree(*session_);
    LibrarySettings settings(*session_);
    auto first = tree.create_category("甲");
    auto second = tree.create_category("乙");
    EXPECT_EQ("modified_at", settings.get_shelf_sort(first.uuid).field);
    EXPECT_EQ("desc", settings.get_shelf_sort().direction);
    settings.set_category_sort(first.uuid, {"title", "asc"});
    settings.set_default_sort({"created_at", "desc"});
    tree.rename_category(first.uuid, "新甲");
    tree.move_category(first.uuid, second.uuid, 0);
    EXPECT_EQ("title", settings.get_shelf_sort(first.uuid).field);
    EXPECT_EQ("created_at", settings.get_shelf_sort(second.uuid).field);
    EXPECT_THROW(tree.move_category(second.uuid, first.uuid, 0), LibraryError);
    EXPECT_THROW(tree.move_category(first.uuid, first.uuid, 0), LibraryError);
    EXPECT_THROW(settings.set_category_sort(first.uuid, {"invalid", "asc"}), LibraryError);
    EXPECT_EQ("asc", settings.get_shelf_sort(first.uuid).direction);
}

// 末次更新失败后文档关系、树、偏好及版本均恢复，重试仅删除目标。
TEST_F(ContentTest, RestoresCategoryOnLateFailure) {
    Taxonomy tree(*session_);
    Document docs(*session_);
    LibrarySettings settings(*session_);
    auto parent = tree.create_category("层");
    auto child = tree.create_category("层", parent.uuid);
    auto note = docs.create("文档", parent.uuid);
    settings.set_category_sort(parent.uuid, {"title", "asc"});
    settings.set_category_sort(child.uuid, {"created_at", "asc"});
    auto before = docs.list().content_epoch;
    inject(
        "CREATE TRIGGER fail BEFORE UPDATE ON library_meta BEGIN SELECT raise(ABORT,'fail'); END");
    EXPECT_THROW(tree.delete_category(parent.uuid), LibraryError);
    EXPECT_EQ(before, docs.list().content_epoch);
    EXPECT_EQ(parent.uuid, docs.get(note.uuid).category.value().uuid);
    EXPECT_EQ("title", settings.get_shelf_sort(parent.uuid).field);
    EXPECT_EQ(parent.uuid, tree.list_categories().at(1).parent_uuid.value());
    inject("DROP TRIGGER fail");
    EXPECT_EQ(1, tree.delete_category(parent.uuid).promoted_children);
    EXPECT_FALSE(docs.get(note.uuid).category.has_value());
    EXPECT_FALSE(tree.list_categories().at(0).parent_uuid.has_value());
    EXPECT_EQ("created_at", settings.get_shelf_sort(child.uuid).field);
    EXPECT_THROW(settings.get_shelf_sort(parent.uuid), LibraryError);
}

} // namespace markdownshelf::tests

#if defined(_MSC_VER) && !defined(__clang__)
#pragma warning(pop)
#endif
