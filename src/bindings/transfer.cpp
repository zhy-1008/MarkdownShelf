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
        .def_readonly("items", &ImportPlan::items);
    py::class_<Import>(module, "Import")
        .def(py::init<LibrarySession &>(), py::keep_alive<1, 2>())
        .def_static("title", &Import::title, py::arg("item"),
                    py::arg("title_override") = py::none(), py::arg("target") = py::none())
        .def("plan", &Import::plan, py::arg("sources"), py::arg("options") = ImportOptions{},
             py::arg("cancel_token") = py::none(), py::arg("progress_sink") = py::none(),
             Release());
}
