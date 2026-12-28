#include "content_fixture.h"
#include "markdownshelf/taxonomy.h"

#if defined(_MSC_VER) && !defined(__clang__)
// 仅屏蔽 GoogleTest 断言宏中的常量比较误报。
#pragma warning(push)
#pragma warning(disable : 6326)
#endif

namespace markdownshelf::tests {

// 使用固定 Unicode 规则去重并保留原始大小写，同键改名只能针对本行。
TEST_F(ContentTest, PreservesTagDisplayAndRejectsEquivalentNames) {
    Taxonomy taxonomy(*session_);
    auto tag = taxonomy.create_tag("　Straße ");
    EXPECT_EQ("Straße", tag.name);
    EXPECT_EQ(0, tag.active_documents);
    EXPECT_THROW(taxonomy.create_tag("STRASSE"), LibraryError);
    auto renamed = taxonomy.rename_tag(tag.uuid, "STRASSE");
    EXPECT_EQ(tag.uuid, renamed.uuid);
    EXPECT_EQ("STRASSE", renamed.name);
    taxonomy.create_tag("É");
    EXPECT_THROW(taxonomy.create_tag("e\u0301"), LibraryError);
    EXPECT_THROW(taxonomy.rename_tag(tag.uuid, "é"), LibraryError);
    EXPECT_EQ(2u, taxonomy.list_tags().items.size());
}

// 级联清理覆盖回收站，迟发的写入错误必须恢复定义、引用、文档及版本。
TEST_F(ContentTest, RollsBackTagReferencesAndKeepsDocuments) {
    Taxonomy taxonomy(*session_);
    Document docs(*session_);
    auto tag = taxonomy.create_tag("标签");
    auto keep = taxonomy.create_tag("保留");
    auto note = docs.create("活跃", {}, {tag.uuid, keep.uuid, tag.uuid});
    docs.create("回收", {}, {tag.uuid});
    inject("UPDATE documents SET deleted_at=1 WHERE title='回收'");
    auto before = taxonomy.preview_delete_tag(tag.uuid);
    EXPECT_EQ(1, before.active_documents);
    EXPECT_EQ(1, before.trashed_documents);
    inject(
        "CREATE TRIGGER fail BEFORE UPDATE ON library_meta BEGIN SELECT raise(ABORT,'fail'); END");
    EXPECT_THROW(taxonomy.delete_tag(tag.uuid), LibraryError);
    EXPECT_EQ(before.content_epoch, taxonomy.list_tags().content_epoch);
    EXPECT_EQ(2, taxonomy.preview_delete_tag(tag.uuid).removed_links);
    inject("DROP TRIGGER fail");
    auto result = taxonomy.delete_tag(tag.uuid);
    EXPECT_EQ(2, result.removed_links);
    EXPECT_EQ(tag.uuid, result.removed_uuid);
    EXPECT_FALSE(result.retained_uuid.has_value());
    auto saved = docs.get(note.uuid);
    ASSERT_EQ(1u, saved.tags.size());
    EXPECT_EQ(keep.uuid, saved.tags.front().uuid);
    inject("UPDATE documents SET deleted_at=NULL");
    EXPECT_EQ(2u, docs.list().items.size());
    EXPECT_THROW(taxonomy.delete_tag(tag.uuid), LibraryError);
}

} // namespace markdownshelf::tests

#if defined(_MSC_VER) && !defined(__clang__)
#pragma warning(pop)
#endif
