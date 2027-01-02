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

// 一个 Markdown 节点的源码范围，全部偏移均为 LF 原文的零基 UTF-8 字节。
struct Reference {
    // 真值为图片，否则为普通链接。
    bool image;
    // 整个引用的开始位置。
    std::size_t begin;
    // 整个引用的结束位置，不含此字节。
    std::size_t end;
    // 可见文字的开始位置。
    std::size_t label_begin;
    // 可见文字的结束位置。
    std::size_t label_end;
    // 地址首字节，可落在单独的引用定义中。
    std::size_t first;
    // 地址尾后位置。
    std::size_t last;
    // 未解转义的地址。
    std::string raw;
    // 解析器解转义后的地址。
    std::string url;
    // 原始目的地址所在行，从一开始。
    std::size_t line;
    // 行内 Unicode 码点列，从一开始。
    std::size_t column;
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
    // 用于按来源建立依赖图的真实 Markdown 引用。
    std::vector<Reference> references;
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
    // 非网页的待分析文档链接数。
    std::size_t links = 0;
    // 预览列出所有将尝试读取的本地图片绝对路径，含外部目录。
    std::vector<std::filesystem::path> images;
};

// 用户最终确认的单行决策，必须按候选身份提交。
struct ImportResolution {
    // 来源计划中的行 UUID。
    std::string candidate_id;
    // create、skip 或 update。
    std::string action;
    // 更新或明确映射已跳过的文档时指定目标。
    std::optional<std::string> target_uuid;
    // 仅按预览时的版本处理。
    std::optional<std::int64_t> revision;
    // 未填写保留缺省策略，显式空值无效。
    std::optional<std::string> title_override;
};

// 报告中的可定位问题，路径与地址只在本机结果页展示。
struct TransferIssue {
    // 所属来源或导出相对路径。
    std::filesystem::path source_path;
    // 一基行。
    std::size_t line;
    // 一基码点列。
    std::size_t column;
    // 原始地址。
    std::string address;
    // 互斥状态码。
    std::string status;
    // 供界面本地化的原因键。
    std::string reason;
};

// 单篇文档的最终状态，与汇总共同交付主线程。
struct TransferItem {
    // 来源或导出位置。
    std::filesystem::path path;
    // 目标身份，未写入时可为空。
    std::string uuid;
    // 成功、跳过、失败或取消。
    std::string status;
    // 失败或跳过的具体消息键。
    std::string reason;
    // 所属事务是否已回滚。
    bool rolled_back = false;
};

// 独立的最终报告，只累计已提交的文档。
struct TransferReport {
    // 按预览顺序返回每项终态。
    std::vector<TransferItem> items;
    // 互斥状态与原样保留合计。
    std::map<std::string, std::size_t> link_summary{
        {"converted", 0},          {"already_valid", 0}, {"target_missing", 0},
        {"unsupported_format", 0}, {"unrecognized", 0},  {"retained_original", 0}};
    // 未改写文档链接的定位与原因。
    std::vector<TransferIssue> link_issues;
    // 缺失、损坏和离线图片的定位与原因。
    std::vector<TransferIssue> image_issues;
    // 改写的图片引用次数。
    std::size_t images = 0;
    // 成功提交的文档数。
    std::size_t committed = 0;
    // 最终是否因取消而提前结束。
    bool cancelled = false;
    // 清理失败时提示下次开库重试。
    bool cleanup_pending = false;
};

// 图片解码器借用字节并在后台验证，拒绝时保留原引用。
using ImageCheck = std::function<bool(const std::string &)>;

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
    // 仅接受本库当前计划的一整套决策，逐连通组事务提交并返回取消前的精确结果。
    TransferReport commit(const ImportPlan &plan, const std::vector<ImportResolution> &resolutions,
                          std::optional<std::string> category = {},
                          const std::vector<std::string> &tags = {}, CancelToken *token = nullptr,
                          const TransferProgress &progress = {}, const ImageCheck &check = {});

  private:
    // 服务不拥有库连接，所有读写都通过会话。
    LibrarySession &session_;
};

// 导出选择使用稳定身份，选择集可附加书架捕获的内容版本。
struct ExportScope {
    // single、selected、category 或 all。
    std::string kind;
    // 单篇或多选范围的文档 UUID。
    std::vector<std::string> uuids;
    // 指定分类含后代时传入实际分类 UUID。
    std::optional<std::string> category_uuid;
    // 书架选择时的版本，防止全选范围漂移。
    std::optional<std::int64_t> content_epoch;
};

// 预览中的正式文档与最终相对路径，按内部稳定 ID 顺序交付。
struct ExportEntry {
    // 原文档身份，供内部链接解析。
    std::string uuid;
    // 本次读取的正式修订。
    std::int64_t revision;
    // 已分配名称和分类层级，不含输出根。
    std::filesystem::path path;
};

// 仅由核心生成的只读计划，跨线程持有值，预览不保持文件或数据库锁。
struct ExportPlan {
    // 本次预览身份。
    std::string plan_id;
    // 关联的独占库。
    std::string library_uuid;
    // 正式数据快照版本。
    std::int64_t content_epoch;
    // 最终发布到的新目录。
    std::filesystem::path destination;
    // 调用时复核的目标父目录物理身份。
    std::string parent_key;
    // 全部相对输出路径。
    std::vector<ExportEntry> entries;
};

// 四种范围共用一个同步导出服务，后台线程调用，服务寿命不得超过库会话。
class Export {
  public:
    // 借用当前独占库，不接管关闭责任。
    explicit Export(LibrarySession &session) : session_(session) {}
    // 只读决定目标路径，目标父目录必须已存在，选择失效时抛错。
    ExportPlan plan(const ExportScope &scope, const std::filesystem::path &parent,
                    CancelToken *token = nullptr);
    // 复核计划并在同卷暂存，成功才一次发布。过期、取消和 I/O 失败不覆盖已有文件。
    TransferReport run(const ExportPlan &plan, CancelToken *token = nullptr,
                       const TransferProgress &progress = {});

  private:
    // 后台任务期间由绑定或调用方保持存活的会话。
    LibrarySession &session_;
};
} // namespace markdownshelf
