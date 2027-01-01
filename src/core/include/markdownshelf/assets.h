#pragma once
#include "markdownshelf/library.h"

namespace markdownshelf {

// 可跨线程交付的发布结果，不暴露本地路径。
struct AssetRef {
    // 同库内容去重后稳定的图片标识。
    std::string uuid;
    // 唯一允许写入 Markdown 的受控地址。
    std::string uri;
    // 属于调用作业的保留凭据，同图的多个作业彼此独立。
    std::string lease_id;
};

// 借用独占库会话的图片服务。后台线程可并发调用，发布和回收共用维护锁。
class Asset {
  public:
    // 调用方须维持会话寿命，关闭后所有操作均拒绝。
    explicit Asset(LibrarySession &session) : session_(session) {}
    // 接收已由本地解码器验证可读的原始字节，复核格式、去重并发布，失败不返回地址。
    AssetRef stage(std::string data, std::string job_id);
    // 读取已提交图片或此作业暂存图片，返回 MIME 与原始字节，损坏或无权时抛错。
    std::pair<std::string, std::string> read(std::string uuid, std::string job_id);
    // 幂等释放当前作业的保留记录并收集无引用候选。
    void release_job(std::string job_id);
    // 重试已登记的删除，返回仍需处理的文件数。
    std::int64_t collect();

  private:
    friend class Library;
    // 仅开库成功并取得独占后调用，清理上次进程的保留引用。
    void recover();
    // 只在方法调用期间借用，数据库锁由会话管理。
    LibrarySession &session_;
};
} // namespace markdownshelf
