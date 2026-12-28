#pragma once

#include "../../src/core/platform/library_files_win.h"
#include "markdownshelf/documents.h"
#include "markdownshelf/sqlite.h"

#include <gtest/gtest.h>

namespace markdownshelf::tests {

// 每个业务用例拥有独立的真实库，测试线程在清理目录前关闭全部会话。
class ContentTest : public testing::Test {
  protected:
    // 仅在独占创建临时根成功后登记清理路径。
    void SetUp() override {
        auto root = std::filesystem::temp_directory_path() / ("ms-content-" + platform::new_uuid());
        if (!std::filesystem::create_directory(root)) {
            throw std::runtime_error("测试目录已存在");
        }
        parent_ = root;
        auto info = Library::create(root, "测试库");
        session_ = Library::open(info.root, *LibraryLease::acquire(info.root));
    }

    // 放弃测试会话后回收本用例独立创建的临时根。
    void TearDown() override {
        session_.reset();
        if (!parent_.empty()) {
            std::filesystem::remove_all(parent_);
        }
    }

    // 用独立连接创建故障触发器或模拟后续模块数据。
    void inject(std::string_view sql) {
        db::Connection writer(session_->info().root / "library.db", db::OpenMode::read_write);
        writer.execute(sql);
    }

    // 保存已核实由当前用例新建的测试根。
    std::filesystem::path parent_;
    // 持有库独占，服务只在用例内借用。
    std::unique_ptr<LibrarySession> session_;
};

} // namespace markdownshelf::tests
