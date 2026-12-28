#include "content_fixture.h"

#if defined(_MSC_VER) && !defined(__clang__)
// 仅屏蔽 GoogleTest 断言宏中的常量比较误报。
#pragma warning(push)
#pragma warning(disable : 6326)
#endif

namespace markdownshelf::tests {

// 正文规范化、元数据标题独立、冲突回滚和主动关闭后的调用守卫。
TEST_F(ContentTest, SavesOnlyExpectedRevision) {
    Document documents(*session_);
    auto note = documents.create("原始");
    EditToken token{platform::new_uuid(), 8};
    const auto ack =
        documents.save(note.uuid, 1, "# 保留\r\n**中文** 📚", "manual", token, "新标题");
    EXPECT_EQ(2, ack.revision);
    EXPECT_EQ(8, ack.edit_token.edit_seq);
    EXPECT_EQ(2, ack.content_epoch);
    EXPECT_THROW(documents.save(note.uuid, 1, "过期", "manual", token), LibraryError);
    auto saved = documents.get(note.uuid);
    EXPECT_EQ("新标题", saved.title);
    EXPECT_EQ("# 保留\n**中文** 📚", saved.body_md);
    EXPECT_EQ("保留 中文 📚", saved.summary);
    EXPECT_EQ(2, documents.list().content_epoch);
    session_->close();
    EXPECT_THROW(documents.get(note.uuid), LibraryError);
}

// 同一排序键使用整数主键翻页，写入后不允许继续使用旧游标。
TEST_F(ContentTest, PagesAndRollsBackInvalidRelations) {
    Document documents(*session_);
    auto a = documents.create("重复");
    auto b = documents.create("重复");
    ListQuery query{};
    query.sort = {"title", "asc"};
    query.page_size = 1;
    auto first = documents.list(query);
    ASSERT_TRUE(first.cursor.has_value());
    EXPECT_EQ(a.uuid, first.items.at(0).uuid);
    query.cursor = first.cursor;
    EXPECT_EQ(b.uuid, documents.list(query).items.at(0).uuid);
    EXPECT_THROW(documents.create("错误", {}, {platform::new_uuid()}), LibraryError);
    EXPECT_EQ(2, documents.list(query).content_epoch);
    documents.create("新文档");
    EXPECT_THROW(documents.list(query), LibraryError);
}

} // namespace markdownshelf::tests

#if defined(_MSC_VER) && !defined(__clang__)
#pragma warning(pop)
#endif
