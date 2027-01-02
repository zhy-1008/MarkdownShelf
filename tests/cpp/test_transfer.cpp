#include "content_fixture.h"
#include "markdownshelf/transfer.h"
#include <fstream>

#if defined(_MSC_VER) && !defined(__clang__)
// 仅屏蔽 GoogleTest 断言宏中的常量比较误报。
#pragma warning(push)
#pragma warning(disable : 6326)
#endif
namespace markdownshelf::tests {

// 物理别名只产生一行，正文和标题各有独立的默认规则。
TEST_F(ContentTest, ImportPreview) {
    auto path = parent_ / L"原题.MD";
    std::ofstream(path, std::ios::binary) << "# 正文\r\n";
    auto alias = parent_ / "z.txt";
    std::filesystem::create_hard_link(path, alias);
    auto doc = Document(*session_).create("已有");
    Document(*session_).save(doc.uuid, 1, "# 正文\n", "manual", {platform::new_uuid(), 1});
    Import service(*session_);
    auto plan = service.plan({path, alias});
    ASSERT_EQ(plan.items.size(), 1U);
    const auto &item = plan.items.front();
    ASSERT_EQ(item.matches.size(), 1U);
    EXPECT_EQ(item.matches[0].uuid, doc.uuid);
    EXPECT_EQ(Import::title(item, {}), item.source_path.stem().u8string());
    EXPECT_EQ(Import::title(item, {}, &item.matches.front()), "已有");
    EXPECT_THROW(Import::title(item, "　"), LibraryError);
    auto other = service.plan({path}, {"UTF-8", {{item.source_key, " 新题 "}}});
    EXPECT_EQ(Import::title(other.items[0], other.items[0].title_override), "新题");
    EXPECT_EQ(other.items[0].source_path, path);
    EXPECT_EQ(Document(*session_).get(doc.uuid).revision, 2);
}
} // namespace markdownshelf::tests

#if defined(_MSC_VER) && !defined(__clang__)
#pragma warning(pop)
#endif
