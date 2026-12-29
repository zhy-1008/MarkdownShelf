#include "markdownshelf/search.h"
#include "library.h"
#include <pybind11/stl.h>

namespace py = pybind11;

// 跨线程只共享原子取消令牌，查询参数和值结果在持有 GIL 时转换。
void bind_search(py::module_ &module) {
    using namespace markdownshelf;
    py::class_<CancelToken>(module, "CancelToken")
        .def(py::init<>())
        .def("cancel", &CancelToken::cancel)
        .def_property_readonly("cancelled", &CancelToken::cancelled);
    py::class_<SearchQuery>(module, "SearchQuery")
        .def(
            py::init<std::string, std::string, std::optional<std::string>, std::vector<std::string>,
                     std::optional<SortSpec>, int, std::optional<PageCursor>>(),
            py::arg("text").noconvert() = "", py::arg("scope") = "all",
            py::arg("category_uuid") = py::none(),
            py::arg("tag_uuids") = std::vector<std::string>{}, py::arg("sort") = py::none(),
            py::arg("page_size") = 50, py::arg("cursor") = py::none())
        .def_readonly("text", &SearchQuery::text)
        .def_readonly("scope", &SearchQuery::scope)
        .def_readonly("category_uuid", &SearchQuery::category_uuid)
        .def_readonly("tag_uuids", &SearchQuery::tag_uuids)
        .def_readonly("sort", &SearchQuery::sort)
        .def_readonly("page_size", &SearchQuery::page_size)
        .def_readonly("cursor", &SearchQuery::cursor);
    py::class_<MatchRange>(module, "MatchRange")
        .def_readonly("start", &MatchRange::start)
        .def_readonly("end", &MatchRange::end)
        .def_readonly("unit", &MatchRange::unit)
        .def_readonly("source", &MatchRange::source);
    py::class_<SearchHit, DocumentSummary>(module, "SearchHit")
        .def_readonly("category_path", &SearchHit::category_path)
        .def_readonly("tag_names", &SearchHit::tag_names)
        .def_readonly("matches", &SearchHit::matches)
        .def_readonly("relevance_score", &SearchHit::relevance_score);
    py::class_<SearchPage>(module, "SearchPage")
        .def_readonly("items", &SearchPage::items)
        .def_readonly("cursor", &SearchPage::cursor)
        .def_readonly("content_epoch", &SearchPage::content_epoch);
    using Release = py::call_guard<py::gil_scoped_release>;
    py::class_<Search>(module, "Search")
        .def(py::init<LibrarySession &>(), py::keep_alive<1, 2>())
        .def("initialize_empty", &Search::initialize_empty, Release())
        .def("query", &Search::query, py::arg("query") = SearchQuery{},
             py::arg("cancel_token") = py::none(), Release());
}
