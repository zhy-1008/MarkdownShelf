#include "content_fixture.h"
#include "markdownshelf/assets.h"
#include "markdownshelf/taxonomy.h"

#if defined(_MSC_VER) && !defined(__clang__)
// 仅屏蔽 GoogleTest 断言宏中的常量比较误报。
#pragma warning(push)
#pragma warning(disable : 6326)
#endif

namespace markdownshelf::tests {

// 相同内容由两作业持有，首个作业放弃后第二个仍可预览并提交到草稿。
TEST_F(ContentTest, ProtectsSharedAssets) {
    Document docs(*session_);
    Asset assets(*session_);
    const auto note = docs.create("插图");
    const EditToken token{platform::new_uuid(), 1};
    const auto first = platform::new_uuid();
    const std::string svg =
        R"(<svg xmlns="http://www.w3.org/2000/svg" width="8" height="9"><rect width="8" height="9"/></svg>)";
    auto a = assets.stage(svg, first), b = assets.stage(svg, token.edit_session_id);
    EXPECT_EQ(a.uuid, b.uuid);
    EXPECT_NE(a.lease_id, b.lease_id);
    assets.release_job(first);
    EXPECT_THROW(assets.read(a.uuid, first), LibraryError);
    EXPECT_EQ(assets.read(b.uuid, token.edit_session_id).second, svg);
    auto text = "![图](" + b.uri + ")";
    EXPECT_THROW(docs.save(note.uuid, 1, text, "manual", token, {}, {a.lease_id}), LibraryError);
    EXPECT_EQ(docs.get(note.uuid).revision, 1);
    EXPECT_TRUE(docs.put_draft(note.uuid, 1, token, text,
                               R"({"mode":"ir","selection":null,"scroll":0})", {b.lease_id}));
    assets.release_job(token.edit_session_id);
    EXPECT_EQ(assets.read(b.uuid, "").second, svg);
    docs.resolve_draft(note.uuid, token, "restore", 1);
    EXPECT_EQ(assets.collect(), 0);
    EXPECT_EQ(assets.read(b.uuid, "").second, svg);
    docs.save(note.uuid, 2, "`" + text + "`", "manual", token);
    EXPECT_EQ(assets.collect(), 0);
    EXPECT_THROW(assets.read(b.uuid, ""), LibraryError);
}

// 目录元数据和引用登记同正文回滚，撤销故障后同一凭据可安全重试。
TEST_F(ContentTest, RollsBackAssetPublication) {
    Asset assets(*session_);
    Document docs(*session_);
    const auto note = docs.create("回滚");
    const EditToken token{platform::new_uuid(), 1};
    auto image = assets.stage("<svg width=\"8\" height=\"9\"></svg>", token.edit_session_id);
    inject("CREATE TRIGGER stop BEFORE INSERT ON document_assets BEGIN SELECT raise(ABORT,'fail'); "
           "END");
    auto text = "![](" + image.uri + ")";
    EXPECT_THROW(docs.save(note.uuid, 1, text, "manual", token, {}, {image.lease_id}),
                 LibraryError);
    EXPECT_TRUE(docs.get(note.uuid).body_md.empty());
    EXPECT_THROW(assets.read(image.uuid, ""), LibraryError);
    inject("DROP TRIGGER stop");
    docs.save(note.uuid, 1, text, "manual", token, {}, {image.lease_id});
    assets.release_job(token.edit_session_id);
    EXPECT_EQ(assets.read(image.uuid, "").first, "image/svg+xml");
}

// 后到的正式确认不清除新草稿，旧序号也不能在回执后重现。
TEST_F(ContentTest, GuardsDraftSequenceAndRecovery) {
    Document docs(*session_);
    const auto key = docs.create("草稿").uuid;
    const auto epoch = docs.list().content_epoch;
    const EditToken later{platform::new_uuid(), 3};
    const EditToken first{later.edit_session_id, 2};
    const std::string view = R"({"mode":"ir","selection":null,"scroll":0})";
    EXPECT_TRUE(docs.list_drafts().empty());
    EXPECT_TRUE(docs.put_draft(key, 1, later, "草稿📚", view));
    EXPECT_FALSE(docs.put_draft(key, 1, first, "过期", view));
    EXPECT_THROW(docs.preview_draft(key, first), LibraryError);
    EXPECT_EQ(epoch, docs.list().content_epoch);
    docs.save(key, 1, "正式", "auto", first);
    ASSERT_EQ(1u, docs.list_drafts().size());
    EXPECT_EQ(2, docs.list_drafts().front().base_revision);
    EXPECT_EQ("草稿📚", docs.preview_draft(key, later));
    EXPECT_EQ(key, docs.resolve_draft(key, later, "restore", 2));
    EXPECT_EQ("草稿📚", docs.get(key).body_md);
    EXPECT_TRUE(docs.list_drafts().empty());
    EXPECT_FALSE(docs.put_draft(key, 1, later, "重放", view));
}

// 正文和索引变更即使已经执行，最后的草稿清理失败仍须整笔回滚。
TEST_F(ContentTest, RollsBackDraftRemoval) {
    Document docs(*session_);
    const auto key = docs.create("原文").uuid;
    const EditToken token{platform::new_uuid(), 1};
    docs.put_draft(key, 1, token, "草稿", R"({"mode":"source","selection":[1,1],"scroll":0})");
    inject("CREATE TRIGGER stop BEFORE DELETE ON drafts BEGIN SELECT raise(ABORT,'fail'); END");
    EXPECT_THROW(docs.resolve_draft(key, token, "restore", 1), LibraryError);
    EXPECT_THROW(docs.save(key, 1, "正文", "close", token), LibraryError);
    EXPECT_EQ(1, docs.get(key).revision);
    EXPECT_EQ("草稿", docs.preview_draft(key, token));
    EXPECT_EQ(1, docs.list().content_epoch);
}

// 会话布局不参与检索版本；旧库无布局时可读，未来版本禁止改写。
TEST_F(ContentTest, KeepsWorkspaceSeparateFromDocuments) {
    LibrarySettings settings(*session_);
    Document docs(*session_);
    auto a = docs.create("甲");
    auto b = docs.create("乙");
    auto epoch = docs.list().content_epoch;
    EXPECT_EQ("{}", settings.get_workspace_state());
    const std::string value = R"({"version":1,"tabs":[]})";
    settings.set_workspace_state(value);
    EXPECT_EQ(value, settings.get_workspace_state());
    EXPECT_EQ(epoch, docs.list().content_epoch);
    auto items = docs.summaries({b.uuid, platform::new_uuid(), a.uuid, b.uuid});
    ASSERT_EQ(2u, items.size());
    EXPECT_EQ(b.uuid, items.front().uuid);
    EXPECT_FALSE(items.front().last_read_at);
    inject("UPDATE workspace_state SET version=2");
    EXPECT_THROW(settings.get_workspace_state(), LibraryError);
    EXPECT_THROW(settings.set_workspace_state(value), LibraryError);
}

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

// 显式状态可重复提交，只有实际变化会更新列表版本，正文状态保持不变。
TEST_F(ContentTest, SetsAndClearsFavoritesWithoutEditing) {
    Document docs(*session_);
    auto a = docs.create("甲");
    auto b = docs.create("乙");
    ListQuery query{};
    query.scope = "favorites";
    auto empty = docs.list(query);
    EXPECT_TRUE(empty.items.empty());
    EXPECT_FALSE(a.favorite);
    auto first = docs.mutate_batch({a.uuid, a.uuid}, "favorite", true, empty.content_epoch);
    EXPECT_FALSE(first.error);
    EXPECT_EQ(1u, first.changed_uuids.size());
    EXPECT_EQ(empty.content_epoch + 1, first.content_epoch);
    auto both = docs.mutate_batch({a.uuid, b.uuid}, "favorite", true);
    EXPECT_EQ(std::vector<std::string>{b.uuid}, both.changed_uuids);
    EXPECT_EQ(std::vector<std::string>{a.uuid}, both.unchanged_uuids);
    EXPECT_EQ(2u, docs.list(query).items.size());
    auto repeat = docs.mutate_batch({a.uuid, b.uuid}, "favorite", true);
    EXPECT_EQ(both.content_epoch, repeat.content_epoch);
    EXPECT_TRUE(repeat.changed_uuids.empty());
    EXPECT_EQ(2u, repeat.unchanged_uuids.size());
    auto saved = docs.get(a.uuid);
    EXPECT_TRUE(saved.favorite);
    EXPECT_EQ(a.revision, saved.revision);
    EXPECT_EQ(a.modified_at, saved.modified_at);
    EXPECT_EQ(a.last_read_at, saved.last_read_at);
    auto cleared = docs.mutate_batch({a.uuid, b.uuid}, "favorite", false);
    EXPECT_EQ(2u, cleared.changed_uuids.size());
    EXPECT_TRUE(docs.list(query).items.empty());
    EXPECT_FALSE(docs.get(a.uuid).favorite);
}

// 预检失败应返回整批未更改清单，数据库拒绝第二次更新则须撤销第一次。
TEST_F(ContentTest, RejectsInvalidFavoriteBatchAndRollsBackWrites) {
    Document docs(*session_);
    auto a = docs.create("甲").uuid;
    auto b = docs.create("乙").uuid;
    auto before = docs.list().content_epoch;
    auto invalid = docs.mutate_batch({a, b, platform::new_uuid()}, "favorite", true);
    ASSERT_TRUE(invalid.error);
    EXPECT_EQ("NotFound", invalid.error->code);
    EXPECT_EQ(3u, invalid.unchanged_uuids.size());
    EXPECT_TRUE(invalid.changed_uuids.empty());
    EXPECT_EQ(before, invalid.content_epoch);
    inject("CREATE TRIGGER fail BEFORE UPDATE OF favorite ON documents "
           "WHEN EXISTS(SELECT 1 FROM documents WHERE favorite=1) "
           "BEGIN SELECT raise(ABORT,'fail'); END");
    EXPECT_THROW(docs.mutate_batch({a, b}, "favorite", true), LibraryError);
    EXPECT_FALSE(docs.get(a).favorite);
    EXPECT_FALSE(docs.get(b).favorite);
    EXPECT_EQ(before, docs.list().content_epoch);
    inject("DROP TRIGGER fail");
    EXPECT_EQ(2u, docs.mutate_batch({a, b}, "favorite", true).changed_uuids.size());
}

// 移动只修改实际变更项，第二篇失败时撤销整批归属和版本。
TEST_F(ContentTest, MovesSelectionAtomically) {
    Document docs(*session_);
    auto target = Taxonomy(*session_).create_category("分类").uuid;
    auto a = docs.create("甲").uuid;
    auto b = docs.create("乙").uuid;
    auto epoch = docs.list().content_epoch;
    inject("CREATE TRIGGER fail BEFORE UPDATE OF category_id ON documents "
           "WHEN EXISTS(SELECT 1 FROM documents WHERE category_id IS NOT NULL) "
           "BEGIN SELECT raise(ABORT,'fail'); END");
    EXPECT_THROW(docs.mutate_batch({a, b}, "move", {}, epoch, target), LibraryError);
    EXPECT_FALSE(docs.get(a).category);
    EXPECT_FALSE(docs.get(b).category);
    EXPECT_EQ(epoch, docs.list().content_epoch);
    inject("DROP TRIGGER fail");
    auto moved = docs.mutate_batch({a, a, b}, "move", {}, epoch, target);
    EXPECT_EQ(2u, moved.changed_uuids.size());
    EXPECT_EQ(target, docs.get(a).category.value().uuid);
    EXPECT_EQ(moved.content_epoch, docs.mutate_batch({a, b}, "move", {}, {}, target).content_epoch);
    EXPECT_EQ(2u, docs.mutate_batch({a, b}, "move", {}, epoch).unchanged_uuids.size());
    EXPECT_EQ(2u, docs.mutate_batch({a, b}, "move").changed_uuids.size());
}

// 只有显式激活才使文档出现在最近阅读，版本与正文相互独立。
TEST_F(ContentTest, RecordsOnlyExplicitReading) {
    Document docs(*session_);
    auto a = docs.create("甲");
    docs.create("乙");
    ListQuery recent{};
    recent.scope = "recent";
    EXPECT_FALSE(docs.get(a.uuid).last_read_at);
    EXPECT_TRUE(docs.list(recent).items.empty());
    const auto read = docs.mark_read(a.uuid);
    EXPECT_EQ(3, read.content_epoch);
    EXPECT_EQ(a.uuid, read.uuid);
    auto page = docs.list(recent);
    ASSERT_EQ(1u, page.items.size());
    EXPECT_EQ(read.last_read_at, page.items.front().last_read_at);
    EXPECT_EQ(a.modified_at, page.items.front().modified_at);
    EXPECT_EQ(a.revision, docs.get(a.uuid).revision);
    inject("UPDATE documents SET last_read_at=1");
    EXPECT_GT(docs.mark_read(a.uuid).last_read_at, 1);
    EXPECT_EQ(a.uuid, docs.list(recent).items.front().uuid);
}

// 已回收目标和版本写入故障均不能留下阅读记录。
TEST_F(ContentTest, RollsBackReading) {
    Document docs(*session_);
    auto a = docs.create("甲");
    inject(
        "CREATE TRIGGER fail BEFORE UPDATE ON library_meta BEGIN SELECT raise(ABORT,'fail'); END");
    EXPECT_THROW(docs.mark_read(a.uuid), LibraryError);
    EXPECT_FALSE(docs.get(a.uuid).last_read_at);
    inject("DROP TRIGGER fail; UPDATE documents SET deleted_at=1");
    EXPECT_THROW(docs.mark_read(a.uuid), LibraryError);
    EXPECT_EQ(1, docs.list().content_epoch);
}

} // namespace markdownshelf::tests

#if defined(_MSC_VER) && !defined(__clang__)
#pragma warning(pop)
#endif
