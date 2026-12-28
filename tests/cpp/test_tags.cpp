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

// 单篇和批量使用同一差量入口，重复命令不额外递增版本。
TEST_F(ContentTest, ChangesOnlyRequestedTagLinks) {
    Taxonomy tags(*session_);
    Document docs(*session_);
    auto old = tags.create_tag("旧").uuid;
    auto next = tags.create_tag("新").uuid;
    auto keep = tags.create_tag("保留").uuid;
    auto a = docs.create("甲", {}, {keep, old});
    auto b = docs.create("乙");
    auto single = docs.change_tags({b.uuid}, {next});
    EXPECT_EQ(1, single.active_documents);
    EXPECT_EQ(1, single.added_links);
    auto result =
        docs.change_tags({a.uuid, b.uuid, a.uuid}, {next, next}, {old, old}, single.content_epoch);
    EXPECT_EQ(1, result.active_documents);
    EXPECT_EQ(0, result.trashed_documents);
    EXPECT_EQ(1, result.added_links);
    EXPECT_EQ(1, result.removed_links);
    EXPECT_EQ(single.content_epoch + 1, result.content_epoch);
    EXPECT_EQ(2u, docs.get(a.uuid).tags.size());
    EXPECT_EQ(2, tags.preview_delete_tag(next).active_documents);
    EXPECT_EQ(0, tags.preview_delete_tag(old).active_documents);
    auto again = docs.change_tags({a.uuid, b.uuid}, {next}, {old});
    EXPECT_EQ(0, again.active_documents);
    EXPECT_EQ(result.content_epoch, again.content_epoch);
    EXPECT_THROW(docs.change_tags({a.uuid}, {}, {keep}, single.content_epoch), LibraryError);
    EXPECT_THROW(docs.change_tags({a.uuid}, {keep}, {keep}), LibraryError);
    EXPECT_EQ(1, tags.preview_delete_tag(keep).active_documents);
}

// 无效批次或先增后删期间的失败不得残留部分关联。
TEST_F(ContentTest, RejectsTrashedDocumentsAndRollsBackTagEdits) {
    Taxonomy tags(*session_);
    Document docs(*session_);
    auto a = tags.create_tag("A").uuid;
    auto b = tags.create_tag("B").uuid;
    auto live = docs.create("活跃", {}, {a});
    auto trash = docs.create("回收", {}, {a});
    inject("UPDATE documents SET deleted_at=1 WHERE title='回收'");
    const auto before = docs.list().content_epoch;
    EXPECT_THROW(docs.change_tags({live.uuid, trash.uuid}, {b}, {a}), LibraryError);
    EXPECT_THROW(docs.change_tags({live.uuid}, {b}, {platform::new_uuid()}), LibraryError);
    inject(
        "CREATE TRIGGER fail BEFORE DELETE ON document_tags BEGIN SELECT raise(ABORT,'fail'); END");
    EXPECT_THROW(docs.change_tags({live.uuid}, {b}, {a}), LibraryError);
    EXPECT_EQ(0, tags.preview_delete_tag(b).removed_links);
    EXPECT_EQ(0, tags.preview_delete_tag(b).active_documents);
    EXPECT_EQ(1, tags.preview_delete_tag(a).active_documents);
    EXPECT_EQ(1, tags.preview_delete_tag(a).trashed_documents);
    EXPECT_EQ(before, docs.list().content_epoch);
}

} // namespace markdownshelf::tests

#if defined(_MSC_VER) && !defined(__clang__)
#pragma warning(pop)
#endif
