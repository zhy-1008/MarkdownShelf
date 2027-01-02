#include "markdownshelf/transfer.h"
#include "library.h"
#include <pybind11/functional.h>
#include <pybind11/stl.h>
#include <pybind11/stl/filesystem.h>

namespace py = pybind11;

// 值转换在 GIL 内完成，纯核心服务释放 GIL。函数适配器仅回调期间获取 GIL。
void bind_transfer(py::module_ &module) {
    using namespace markdownshelf;
    using Release = py::call_guard<py::gil_scoped_release>;
    py::class_<ImportOptions>(module, "ImportOptions")
        .def(py::init<std::string, std::map<std::string, std::string>>(),
             py::arg("encoding") = "UTF-8",
             py::arg("title_overrides_by_source_key") = std::map<std::string, std::string>{})
        .def_readonly("encoding", &ImportOptions::encoding)
        .def_readonly("title_overrides_by_source_key",
                      &ImportOptions::title_overrides_by_source_key);
    py::class_<ImportMatch>(module, "ImportMatch")
        .def_readonly("uuid", &ImportMatch::uuid)
        .def_readonly("title", &ImportMatch::title)
        .def_readonly("revision", &ImportMatch::revision);
    py::class_<ImportCandidate>(module, "ImportCandidate")
        .def_readonly("candidate_id", &ImportCandidate::candidate_id)
        .def_readonly("source_key", &ImportCandidate::source_key)
        .def_readonly("source_path", &ImportCandidate::source_path)
        .def_readonly("default_title", &ImportCandidate::default_title)
        .def_readonly("title_override", &ImportCandidate::title_override)
        .def_readonly("fingerprint", &ImportCandidate::fingerprint)
        .def_readonly("duplicate_of", &ImportCandidate::duplicate_of)
        .def_readonly("matches", &ImportCandidate::matches)
        .def_readonly("error", &ImportCandidate::error);
    py::class_<ImportPlan>(module, "ImportPlan")
        .def_readonly("plan_id", &ImportPlan::plan_id)
        .def_readonly("library_uuid", &ImportPlan::library_uuid)
        .def_readonly("encoding", &ImportPlan::encoding)
        .def_readonly("items", &ImportPlan::items)
        .def_readonly("images", &ImportPlan::images)
        .def_readonly("links", &ImportPlan::links);
    py::class_<ImportResolution>(module, "ImportResolution")
        .def(py::init<std::string, std::string, std::optional<std::string>,
                      std::optional<std::int64_t>, std::optional<std::string>>(),
             py::arg("candidate_id"), py::arg("action"), py::arg("target_uuid") = py::none(),
             py::arg("revision") = py::none(), py::arg("title_override") = py::none())
        .def_readonly("candidate_id", &ImportResolution::candidate_id)
        .def_readonly("action", &ImportResolution::action)
        .def_readonly("target_uuid", &ImportResolution::target_uuid)
        .def_readonly("revision", &ImportResolution::revision)
        .def_readonly("title_override", &ImportResolution::title_override);
    py::class_<TransferItem>(module, "TransferItem")
        .def_readonly("path", &TransferItem::path)
        .def_readonly("uuid", &TransferItem::uuid)
        .def_readonly("status", &TransferItem::status)
        .def_readonly("reason", &TransferItem::reason)
        .def_readonly("rolled_back", &TransferItem::rolled_back);
    py::class_<TransferIssue>(module, "TransferIssue")
        .def_readonly("source_path", &TransferIssue::source_path)
        .def_readonly("line", &TransferIssue::line)
        .def_readonly("column", &TransferIssue::column)
        .def_readonly("address", &TransferIssue::address)
        .def_readonly("status", &TransferIssue::status)
        .def_readonly("reason", &TransferIssue::reason);
    py::class_<TransferReport>(module, "TransferReport")
        .def_readonly("items", &TransferReport::items)
        .def_readonly("committed", &TransferReport::committed)
        .def_readonly("images", &TransferReport::images)
        .def_readonly("link_summary", &TransferReport::link_summary)
        .def_readonly("link_issues", &TransferReport::link_issues)
        .def_readonly("image_issues", &TransferReport::image_issues)
        .def_readonly("cancelled", &TransferReport::cancelled)
        .def_readonly("cleanup_pending", &TransferReport::cleanup_pending);
    py::class_<ExportScope>(module, "ExportScope")
        .def(py::init<std::string, std::vector<std::string>, std::optional<std::string>,
                      std::optional<std::int64_t>>(),
             py::arg("kind"), py::arg("uuids") = std::vector<std::string>{},
             py::arg("category_uuid") = py::none(), py::arg("content_epoch") = py::none())
        .def_readonly("kind", &ExportScope::kind)
        .def_readonly("uuids", &ExportScope::uuids)
        .def_readonly("category_uuid", &ExportScope::category_uuid)
        .def_readonly("content_epoch", &ExportScope::content_epoch);
    py::class_<ExportEntry>(module, "ExportEntry")
        .def_readonly("uuid", &ExportEntry::uuid)
        .def_readonly("revision", &ExportEntry::revision)
        .def_readonly("path", &ExportEntry::path);
    py::class_<ExportPlan>(module, "ExportPlan")
        .def_readonly("plan_id", &ExportPlan::plan_id)
        .def_readonly("library_uuid", &ExportPlan::library_uuid)
        .def_readonly("content_epoch", &ExportPlan::content_epoch)
        .def_readonly("destination", &ExportPlan::destination)
        .def_readonly("entries", &ExportPlan::entries);
    py::class_<Export>(module, "Export")
        .def(py::init<LibrarySession &>(), py::keep_alive<1, 2>())
        .def("plan", &Export::plan, py::arg("scope"), py::arg("destination"),
             py::arg("cancel_token") = py::none(), Release())
        .def("run", &Export::run, py::arg("plan"), py::arg("cancel_token") = py::none(),
             py::arg("progress_sink") = py::none(), Release());
    py::class_<Import>(module, "Import")
        .def(py::init<LibrarySession &>(), py::keep_alive<1, 2>())
        .def_static("title", &Import::title, py::arg("item"),
                    py::arg("title_override") = py::none(), py::arg("target") = py::none())
        .def("plan", &Import::plan, py::arg("sources"), py::arg("options") = ImportOptions{},
             py::arg("cancel_token") = py::none(), py::arg("progress_sink") = py::none(), Release())
        .def(
            "commit",
            // 按需借用已有的离线图片解码器，原始字节不得经过 UTF-8 转换。
            [](Import &service, const ImportPlan &plan, const std::vector<ImportResolution> &rows,
               std::optional<std::string> category, const std::vector<std::string> &tags,
               CancelToken *token, const TransferProgress &progress) {
                py::object validator;
                if (!plan.images.empty())
                    validator =
                        py::module_::import("markdownshelf.controllers.images").attr("valid_image");
                py::gil_scoped_release release;
                return service.commit(plan, rows, category, tags, token, progress,
                                      // 解码发生在后台线程，回调返回后立即释放 GIL。
                                      [&](const std::string &bytes) {
                                          py::gil_scoped_acquire acquire;
                                          return validator(py::bytes(bytes)).cast<bool>();
                                      });
            },
            py::arg("plan"), py::arg("resolutions"), py::arg("category_uuid") = py::none(),
            py::arg("tag_uuids") = std::vector<std::string>{}, py::arg("cancel_token") = py::none(),
            py::arg("progress_sink") = py::none());
}
