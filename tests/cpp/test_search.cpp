#include "../../src/core/domain/content.h"
#include "content_fixture.h"
#include "markdownshelf/search.h"
#include "markdownshelf/taxonomy.h"

#if defined(_MSC_VER) && !defined(__clang__)
// 仅屏蔽 GoogleTest 断言宏中的常量比较误报。
#pragma warning(push)
#pragma warning(disable : 6326)
#endif

namespace markdownshelf::tests {
// 只有祖先分类含 C++ 且同篇正文含 allocator 才能同时满足两个条件。
TEST_F(ContentTest, MatchesAcrossFieldsAndRollsBackDeletion) {
    Search search(*session_);
    search.initialize_empty();
    Taxonomy tree(*session_);
    Document docs(*session_);
    auto root = tree.create_category("C++");
    auto leaf = tree.create_category("内存", root.uuid);
    auto tag = tree.create_tag("系统");
    auto a = docs.create("笔记", leaf.uuid, {tag.uuid});
    docs.create("反例", leaf.uuid);
    docs.create("allocator");
    docs.save(a.uuid, 1, "📚 `allocator`", "manual", {platform::new_uuid(), 1});
    SearchQuery q{"C++ allocator"};
    const auto page = search.query(q);
    ASSERT_EQ(1u, page.items.size());
    const auto &hit = page.items.front();
    EXPECT_EQ(a.uuid, hit.uuid);
    EXPECT_EQ("C++ / 内存", hit.category_path);
    EXPECT_EQ(0, hit.matches.at("category_path").front().start);
    EXPECT_EQ("inline_code", hit.matches.at("body").front().source);
    EXPECT_EQ(0, hit.excerpts.at("inline_code").first);
    EXPECT_EQ("📚 `allocator`", hit.excerpts.at("inline_code").second);
    EXPECT_GT(hit.relevance_score.value(), 0.0);
    inject(
        "CREATE TRIGGER fail BEFORE UPDATE ON library_meta BEGIN SELECT raise(ABORT,'fail'); END");
    EXPECT_THROW(tree.delete_category(root.uuid), LibraryError);
    EXPECT_EQ(page.content_epoch, search.query(q).content_epoch);
    EXPECT_EQ(1u, search.query(q).items.size());
    inject("DROP TRIGGER fail");
    tree.delete_category(root.uuid);
    EXPECT_TRUE(search.query(q).items.empty());
    EXPECT_EQ(1u, search.query({"系统 allocator"}).items.size());
    docs.change_tags({a.uuid}, {}, {tag.uuid});
    EXPECT_TRUE(search.query({"系统 allocator"}).items.empty());
}

// 空白筛选不依赖索引，标点没有匹配，取消令牌不能污染后续请求。
TEST_F(ContentTest, DistinguishesEmptySearchAndCancellation) {
    Search search(*session_);
    Document docs(*session_);
    docs.create("普通");
    EXPECT_THROW(search.query({"普通"}), LibraryError);
    EXPECT_THROW(search.initialize_empty(), LibraryError);
    EXPECT_TRUE(search.query({"!!!"}).items.empty());
    CancelToken stop;
    stop.cancel();
    EXPECT_THROW(search.query({}, &stop), LibraryError);
    EXPECT_FALSE(search.query({}).items.front().relevance_score);
}
// 通过未来回收站复用的事务钩子验证移除与恢复，重算时取最新路径。
TEST_F(ContentTest, ReprojectsRestoredDocument) {
    Search search(*session_);
    search.initialize_empty();
    Document docs(*session_);
    Taxonomy tree(*session_);
    auto parent = tree.create_category("Old");
    auto note = docs.create("Body", parent.uuid);
    // 仅在测试夹具中模拟删除状态，活动槽仍由真实事务维护。
    auto change = [&](bool trash) {
        detail::SessionAccess::run(*session_, true,
                                   // 此库仅含一行，文档 ID 固定为 1。
                                   [&](db::Connection &db) {
                                       db.execute(trash ? "UPDATE documents SET deleted_at=1"
                                                        : "UPDATE documents SET deleted_at=NULL");
                                       detail::changed(db, {1});
                                   });
    };
    change(true);
    EXPECT_TRUE(search.query({"Body"}).items.empty());
    tree.rename_category(parent.uuid, "New");
    change(false);
    EXPECT_EQ(note.uuid, search.query({"New Body"}).items.at(0).uuid);
    EXPECT_TRUE(search.query({"Old"}).items.empty());
}

// 固定文档长度，完整词加分相同时标题字段权重高于正文，排序分值保持正数。
TEST_F(ContentTest, OrdersFinalRelevanceAndMetadata) {
    Search search(*session_);
    search.initialize_empty();
    Document docs(*session_);
    auto a = docs.create("needle");
    auto b = docs.create("plain");
    docs.save(a.uuid, 1, "plain", "manual", {platform::new_uuid(), 1});
    docs.save(b.uuid, 1, "needle", "manual", {platform::new_uuid(), 1});
    auto page = search.query({"needle"});
    ASSERT_EQ(2u, page.items.size());
    EXPECT_EQ(a.uuid, page.items[0].uuid);
    EXPECT_GT(page.items[0].relevance_score.value(), page.items[1].relevance_score.value());
    EXPECT_GT(page.items[1].relevance_score.value(), 0);
    EXPECT_EQ("body_text", page.items[1].matches.at("body").at(0).source);
}
} // namespace markdownshelf::tests

#if defined(_MSC_VER) && !defined(__clang__)
#pragma warning(pop)
#endif
