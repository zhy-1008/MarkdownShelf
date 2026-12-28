#include "session_lock_win.h"

#include "library_files_win.h"

namespace markdownshelf::platform {

// 专用线程等待退出信号，防止获取线程重复进入 Windows 可重入互斥对象。
SessionLock::SessionLock(const std::string &uuid) {
    const auto name = L"Local\\MarkdownShelf." + std::wstring(uuid.begin(), uuid.end());
    Handle mutex(CreateMutexW(nullptr, FALSE, name.c_str()));
    if (!mutex) {
        throw LibraryError(LibraryErrorCode::io_error, "library.mutex_failed");
    }
    std::promise<DWORD> acquired;
    auto ready = acquired.get_future();
    owner_ = std::thread(
        // 只向构造线程报告一次获取结果，遗弃的锁仍需重新验证库和路径。
        [handle = std::move(mutex), result = std::move(acquired),
         stop = stop_.get_future()]() mutable {
            const auto status = WaitForSingleObject(handle.get(), 0);
            result.set_value(status);
            if (status == WAIT_OBJECT_0 || status == WAIT_ABANDONED) {
                stop.wait();
                ReleaseMutex(handle.get());
            }
        });
    const auto status = ready.get();
    if (status != WAIT_OBJECT_0 && status != WAIT_ABANDONED) {
        owner_.join();
        if (status == WAIT_TIMEOUT) {
            throw LibraryError(LibraryErrorCode::library_busy, "library.path_busy");
        }
        throw LibraryError(LibraryErrorCode::io_error, "library.mutex_failed");
    }
}

// 在调用方返回之前确保系统对象已释放，避免下一次开库出现短暂假占用。
SessionLock::~SessionLock() {
    stop_.set_value();
    owner_.join();
}

} // namespace markdownshelf::platform
