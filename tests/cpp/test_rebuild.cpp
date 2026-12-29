#include "../../src/core/domain/content.h"
#include "content_fixture.h"
#include "markdownshelf/search.h"

#if defined(_MSC_VER) && !defined(__clang__)
// 仅屏蔽 GoogleTest 断言宏中的常量比较误报。
#pragma warning(push)
#pragma warning(disable : 6326)
#endif

namespace markdownshelf::tests {
// 初建覆盖旧数据，双槽切换期间能查询原槽，恢复前再次修改也必须追补。
TEST_F(ContentTest, BuildsReplaysAndSwaps) {
    Document docs(*session_);
    Search search(*session_);
    auto note = docs.create("initial");
    EXPECT_TRUE(search.needs_rebuild());
    auto first = search.rebuild();
    EXPECT_FALSE(search.needs_rebuild());
    EXPECT_EQ("a", first.active_slot);
    EXPECT_EQ(1, first.documents);
    bool changed = false;
    auto second = search.rebuild(
        nullptr,
        // 进度回调在锁外，用正常写事务模拟扫描后的变化。
        [&](IndexProgress step) {
            if (step.phase == IndexPhase::scan && step.done) {
                EXPECT_EQ(1u, search.query({"initial"}).items.size());
                EXPECT_THROW(Search(*session_).rebuild(), LibraryError);
                docs.save(note.uuid, 1, "changed", "manual", {platform::new_uuid(), 1});
                docs.create("second");
            } else if (step.phase == IndexPhase::catch_up && !changed) {
                changed = true;
                docs.save(note.uuid, 2, "final", "manual", {platform::new_uuid(), 2});
            }
        });
    EXPECT_EQ("b", second.active_slot);
    EXPECT_EQ(2, second.documents);
    EXPECT_EQ(3, second.replayed);
    EXPECT_FALSE(second.cleanup_pending);
    EXPECT_EQ(1u, search.query({"final"}).items.size());
    EXPECT_TRUE(search.query({"changed"}).items.empty());
}

// 永久删除后仍能按追补表的 ID 删除影子行，初扫和追补之间无外键级联。
TEST_F(ContentTest, ReplaysPhysicalDeletion) {
    Search search(*session_);
    Document docs(*session_);
    docs.create("gone");
    auto report = search.rebuild(nullptr,
                                 // 在初扫完成后通过业务事务钩子模拟永久删除。
                                 [&](IndexProgress step) {
                                     if (step.phase == IndexPhase::scan && step.done) {
                                         detail::SessionAccess::run(
                                             *session_, true,
                                             // 即使目标已消失，追补仍要记录原来的 ID。
                                             [](db::Connection &db) {
                                                 db.execute("DELETE FROM documents WHERE id=1");
                                                 detail::changed(db, {1});
                                             });
                                     }
                                 });
    EXPECT_EQ(0, report.documents);
    EXPECT_EQ(1, report.replayed);
    EXPECT_TRUE(search.query({"gone"}).items.empty());
}

// 取消或切换事务失败，活动索引和版本必须保持可用。
TEST_F(ContentTest, PreservesActiveOnCancelOrFailure) {
    Search search(*session_);
    Document docs(*session_);
    docs.create("kept");
    auto active = search.rebuild();
    CancelToken stop;
    // 在安全批次边界请求中止。
    auto cancel = [&](IndexProgress step) {
        if (step.done)
            stop.cancel();
    };
    EXPECT_THROW(search.rebuild(&stop, cancel), LibraryError);
    EXPECT_FALSE(search.needs_rebuild());
    inject("CREATE TRIGGER fail BEFORE UPDATE OF active_fts_slot ON library_meta BEGIN SELECT "
           "raise(ABORT,'fail'); END");
    EXPECT_THROW(search.rebuild(), LibraryError);
    auto page = search.query({"kept"});
    EXPECT_EQ(active.content_epoch, page.content_epoch);
    EXPECT_EQ(1u, page.items.size());
    inject("DROP TRIGGER fail");
    EXPECT_EQ("b", search.rebuild().active_slot);
}
} // namespace markdownshelf::tests

#if defined(_MSC_VER) && !defined(__clang__)
#pragma warning(pop)
#endif
