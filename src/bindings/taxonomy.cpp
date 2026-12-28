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
        .def("get_shelf_sort", &LibrarySettings::get_shelf_sort,
             py::arg("category_uuid") = py::none(), Release())
        .def("set_category_sort", &LibrarySettings::set_category_sort, py::arg("category_uuid"),
             py::arg("sort"), Release())
        .def("set_default_sort", &LibrarySettings::set_default_sort, py::arg("sort"), Release());
    py::class_<Taxonomy>(module, "Taxonomy")
        .def(py::init<LibrarySession &>(), py::keep_alive<1, 2>())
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
