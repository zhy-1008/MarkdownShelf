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
        .def_property_readonly("cancelled", &CancelToken::cancelled)
        .def_property_readonly("publishing", &CancelToken::publishing);
    py::enum_<IndexPhase>(module, "IndexPhase")
        .value("SCAN", IndexPhase::scan)
        .value("CATCH_UP", IndexPhase::catch_up)
        .value("VERIFY", IndexPhase::verify);
    py::class_<IndexProgress>(module, "IndexProgress")
        .def_readonly("phase", &IndexProgress::phase)
        .def_readonly("done", &IndexProgress::done)
        .def_readonly("total", &IndexProgress::total);
    py::class_<IndexRebuildReport>(module, "IndexRebuildReport")
        .def_readonly("active_slot", &IndexRebuildReport::active_slot)
        .def_readonly("index_version", &IndexRebuildReport::index_version)
        .def_readonly("documents", &IndexRebuildReport::documents)
        .def_readonly("replayed", &IndexRebuildReport::replayed)
        .def_readonly("content_epoch", &IndexRebuildReport::content_epoch)
        .def_readonly("publish_ms", &IndexRebuildReport::publish_ms)
        .def_readonly("cleanup_pending", &IndexRebuildReport::cleanup_pending);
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
        .def_readonly("excerpts", &SearchHit::excerpts)
        .def_readonly("relevance_score", &SearchHit::relevance_score);
    py::class_<SearchPage>(module, "SearchPage")
        .def_readonly("items", &SearchPage::items)
        .def_readonly("cursor", &SearchPage::cursor)
        .def_readonly("content_epoch", &SearchPage::content_epoch);
    using Release = py::call_guard<py::gil_scoped_release>;
    py::class_<Search>(module, "Search")
        .def(py::init<LibrarySession &>(), py::keep_alive<1, 2>())
        .def("initialize_empty", &Search::initialize_empty, Release())
        .def("needs_rebuild", &Search::needs_rebuild, Release())
        .def(
            "rebuild",
            // 外层持有可调用对象，释放 GIL 后仅捕获引用。退出时先重新取得 GIL 再释放 Python 引用。
            [](Search &search, CancelToken *token, py::object sink) {
                const bool notify = !sink.is_none();
                if (notify && !PyCallable_Check(sink.ptr()))
                    throw py::type_error("search.invalid_progress");
                py::gil_scoped_release release;
                return search.rebuild(
                    token,
                    // 事务外短时获取 GIL，按值交付回调参数，失败由核心撤销未发布槽。
                    [&](IndexProgress progress) {
                        if (notify) {
                            py::gil_scoped_acquire acquire;
                            sink(py::cast(std::move(progress)));
                        }
                    });
            },
            py::arg("cancel_token") = py::none(), py::arg("progress_sink") = py::none())
        .def("query", &Search::query, py::arg("query") = SearchQuery{},
             py::arg("cancel_token") = py::none(), Release());
}
