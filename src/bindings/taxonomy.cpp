#include "markdownshelf/taxonomy.h"
#include "library.h"
#include <pybind11/stl.h>

namespace py = pybind11;

// 服务对象延长对应会话对象寿命，读写操作只在 C++ 内进行。
void bind_taxonomy(py::module_ &module) {
    using namespace markdownshelf;
    using Release = py::call_guard<py::gil_scoped_release>;
    py::class_<CategorySummary>(module, "CategorySummary")
        .def_readonly("uuid", &CategorySummary::uuid)
        .def_readonly("name", &CategorySummary::name)
        .def_readonly("parent_uuid", &CategorySummary::parent_uuid)
        .def_readonly("position", &CategorySummary::position);
    py::class_<CategoryDeleteResult>(module, "CategoryDeleteResult")
        .def_readonly("uuid", &CategoryDeleteResult::uuid)
        .def_readonly("direct_documents", &CategoryDeleteResult::direct_documents)
        .def_readonly("promoted_children", &CategoryDeleteResult::promoted_children)
        .def_readonly("affected_documents", &CategoryDeleteResult::affected_documents)
        .def_readonly("conflicts", &CategoryDeleteResult::conflicts)
        .def_readonly("content_epoch", &CategoryDeleteResult::content_epoch);
    py::class_<LibrarySettings>(module, "LibrarySettings")
        .def(py::init<LibrarySession &>(), py::keep_alive<1, 2>())
        .def("get_shelf_state", &LibrarySettings::get_shelf_state, Release())
        .def("set_shelf_state", &LibrarySettings::set_shelf_state, py::arg("state").noconvert(),
             Release())
        .def("get_workspace_state", &LibrarySettings::get_workspace_state, Release())
        .def("set_workspace_state", &LibrarySettings::set_workspace_state,
             py::arg("state").noconvert(), Release())
        .def("get_shelf_sort", &LibrarySettings::get_shelf_sort,
             py::arg("category_uuid") = py::none(), Release())
        .def("set_category_sort", &LibrarySettings::set_category_sort, py::arg("category_uuid"),
             py::arg("sort"), Release())
        .def("set_default_sort", &LibrarySettings::set_default_sort, py::arg("sort"), Release());
    py::class_<TagSummary>(module, "TagSummary")
        .def_readonly("uuid", &TagSummary::uuid)
        .def_readonly("name", &TagSummary::name)
        .def_readonly("active_documents", &TagSummary::active_documents);
    py::class_<TagListQuery>(module, "TagListQuery")
        .def(py::init<int, std::optional<PageCursor>>(), py::arg("page_size") = 50,
             py::arg("cursor") = std::nullopt)
        .def_readonly("page_size", &TagListQuery::page_size)
        .def_readonly("cursor", &TagListQuery::cursor);
    py::class_<TagPage>(module, "TagPage")
        .def_readonly("items", &TagPage::items)
        .def_readonly("cursor", &TagPage::cursor)
        .def_readonly("content_epoch", &TagPage::content_epoch);
    py::class_<TagMutationResult>(module, "TagMutationResult")
        .def_readonly("active_documents", &TagMutationResult::active_documents)
        .def_readonly("trashed_documents", &TagMutationResult::trashed_documents)
        .def_readonly("added_links", &TagMutationResult::added_links)
        .def_readonly("removed_links", &TagMutationResult::removed_links)
        .def_readonly("retained_uuid", &TagMutationResult::retained_uuid)
        .def_readonly("removed_uuid", &TagMutationResult::removed_uuid)
        .def_readonly("content_epoch", &TagMutationResult::content_epoch);
    py::class_<Taxonomy>(module, "Taxonomy")
        .def(py::init<LibrarySession &>(), py::keep_alive<1, 2>())
        .def("list_tags", &Taxonomy::list_tags, py::arg("query") = TagListQuery{}, Release())
        .def("create_tag", &Taxonomy::create_tag, py::arg("name").noconvert(), Release())
        .def("rename_tag", &Taxonomy::rename_tag, py::arg("uuid"), py::arg("new_name").noconvert(),
             Release())
        .def("preview_delete_tag", &Taxonomy::preview_delete_tag, py::arg("uuid"), Release())
        .def("delete_tag", &Taxonomy::delete_tag, py::arg("uuid"),
             py::arg("expected_epoch") = py::none(), Release())
        .def("preview_merge_tags", &Taxonomy::preview_merge_tags, py::arg("source_uuid"),
             py::arg("target_uuid"), Release())
        .def("merge_tags", &Taxonomy::merge_tags, py::arg("source_uuid"), py::arg("target_uuid"),
             py::arg("expected_epoch") = py::none(), Release())
        .def("list_categories", &Taxonomy::list_categories, Release())
        .def("create_category", &Taxonomy::create_category, py::arg("name").noconvert(),
             py::arg("parent_uuid") = py::none(), Release())
        .def("rename_category", &Taxonomy::rename_category, py::arg("uuid"),
             py::arg("new_name").noconvert(), Release())
        .def("move_category", &Taxonomy::move_category, py::arg("uuid"), py::arg("parent_uuid"),
             py::arg("position"), Release())
        .def("preview_delete_category", &Taxonomy::preview_delete_category, py::arg("uuid"),
             Release())
        .def("delete_category", &Taxonomy::delete_category, py::arg("uuid"), Release());
}
