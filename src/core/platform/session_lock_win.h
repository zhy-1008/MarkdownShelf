#pragma once

#include <future>
#include <string>
#include <thread>

namespace markdownshelf::platform {

// 一份租约独占一个协调线程，互斥对象在该线程成对获取与释放。
class SessionLock {
  public:
    // uuid 须为已核实的规范库身份，已占用时立即抛出 LibraryBusy。
    explicit SessionLock(const std::string &uuid);
    // 可由任意线程发起释放，等待协调线程交还互斥对象后返回。
    ~SessionLock();

  private:
    // 仅在销毁时唤醒协调线程，允许它执行释放。
    std::promise<void> stop_;
    // 线程不访问 SQLite 或 Python，销毁前必须汇合。
    std::thread owner_;
};

} // namespace markdownshelf::platform
