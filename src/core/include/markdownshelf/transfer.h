#pragma once

#include "markdownshelf/search.h"

namespace markdownshelf {

// 阶段内已完成数和总数。总数为零时仍在枚举，回调只借用至调用结束。
using TransferProgress = std::function<void(std::size_t, std::size_t)>;

// 调用方按批次指定的预览选项，不持有打开的文件。
struct ImportOptions {
    // 无 BOM 文本编码，带 BOM 时以文件为准。
    std::string encoding = "UTF-8";
    // 重算前按物理来源保存的显式编辑，空串仍需显示并阻止提交。
    std::map<std::string, std::string> title_overrides_by_source_key;
};

// 经过字节核对的活跃文档快照，更新时必须复核修订号。
struct ImportMatch {
    // 库内已有文档的稳定身份。
    std::string uuid;
    // 未指定覆盖时保留的原题。
    std::string title;
    // 预览时的正式版本。
    std::int64_t revision;
};

// 自有值描述一个来源。正文按需重读，不在预览中积累整批内容。
struct ImportCandidate {
    // 仅本次计划有效的行身份。
    std::string candidate_id;
    // 物理卷和文件 ID 的稳定编码。
    std::string source_key;
    // 保留原文件名的绝对路径。
    std::filesystem::path source_path;
    // 同一物理来源在本批中的其他路径，供相对链接定位。
    std::vector<std::filesystem::path> aliases;
    // 去除最后一个扩展名的文件名。
    std::string default_title;
    // 明确改题才设置，允许预览中暂存无效值。
    std::optional<std::string> title_override;
    // 规范化后尚未改写链接的 SHA-256。
    std::string fingerprint;
    // 同批首个字节相同的来源，空值表示首篇。
    std::optional<std::filesystem::path> duplicate_of;
    // 标题相同的匹配对象也分别保留。
    std::vector<ImportMatch> matches;
    // 来源读取失败的消息键，成功时为空。
    std::string error;
};

// 计划持有完整预览快照，跨线程只读传递，离开对话框即可释放。
struct ImportPlan {
    // 随本次重算更新的计划标识。
    std::string plan_id;
    // 防止将计划用于另一文档库。
    std::string library_uuid;
    // 提交时重新解码使用同一策略。
    std::string encoding;
    // 确定顺序的候选及错误行。
    std::vector<ImportCandidate> items;
};

// 无状态导入服务，调用线程借用存活的独占库会话，不缓存 Qt 对象。
class Import {
  public:
    // 调用方负责保持会话存活。
    explicit Import(LibrarySession &session) : session_(session) {}
    // 在工作线程枚举并只读查重，单项错误随行返回，取消整次预览抛出 Cancelled。
    ImportPlan plan(const std::vector<std::filesystem::path> &sources,
                    const ImportOptions &options = {}, CancelToken *token = nullptr,
                    const TransferProgress &progress = {});
    // 复用新建文档标题规则，返回去空白的有效名称或抛出 InvalidInput。
    static std::string title(const ImportCandidate &item,
                             const std::optional<std::string> &override_title,
                             const ImportMatch *target = nullptr);

  private:
    // 服务不拥有库连接，所有读写都通过会话。
    LibrarySession &session_;
};
} // namespace markdownshelf
