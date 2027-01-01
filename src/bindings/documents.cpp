#include "markdownshelf/documents.h"
#include "library.h"
#include "markdownshelf/assets.h"
#include <pybind11/stl.h>

namespace py = pybind11;

// 值参数在释放 GIL 前复制，服务保持所属会话对象存活，显式关闭仍立即生效。
void bind_documents(py::module_ &module) {
    using namespace markdownshelf;
    py::class_<SortSpec>(module, "SortSpec")
        .def(py::init<std::string, std::string>(), py::arg("field") = "modified_at",
             py::arg("direction") = "desc")
        .def_readonly("field", &SortSpec::field)
        .def_readonly("direction", &SortSpec::direction);
    py::class_<PageCursor>(module, "PageCursor")
        .def_readonly("query", &PageCursor::query)
        .def_readonly("content_epoch", &PageCursor::content_epoch)
        .def_readonly("id", &PageCursor::id);
    py::class_<ListQuery>(module, "ListQuery")
        .def(py::init<std::string, std::optional<std::string>, std::vector<std::string>,
                      std::optional<SortSpec>, int, std::optional<PageCursor>, bool>(),
             py::arg("scope") = "all", py::arg("category_uuid") = std::nullopt,
             py::arg("tag_uuids") = std::vector<std::string>{}, py::arg("sort") = std::nullopt,
             py::arg("page_size") = 50, py::arg("cursor") = std::nullopt,
             py::arg("favorite_only").noconvert() = false)
        .def_readonly("scope", &ListQuery::scope)
        .def_readonly("category_uuid", &ListQuery::category_uuid)
        .def_readonly("tag_uuids", &ListQuery::tag_uuids)
        .def_property_readonly("sort", &ListQuery::effective_sort)
        .def_readonly("page_size", &ListQuery::page_size)
        .def_readonly("cursor", &ListQuery::cursor)
        .def_readonly("favorite_only", &ListQuery::favorite_only);
    py::class_<NamedItem>(module, "NamedItem")
        .def_readonly("uuid", &NamedItem::uuid)
        .def_readonly("name", &NamedItem::name);
    py::class_<DocumentSummary>(module, "DocumentSummary")
        .def_readonly("uuid", &DocumentSummary::uuid)
        .def_readonly("title", &DocumentSummary::title)
        .def_readonly("category", &DocumentSummary::category)
        .def_readonly("tags", &DocumentSummary::tags)
        .def_readonly("summary", &DocumentSummary::summary)
        .def_readonly("created_at", &DocumentSummary::created_at)
        .def_readonly("modified_at", &DocumentSummary::modified_at)
        .def_readonly("last_read_at", &DocumentSummary::last_read_at)
        .def_readonly("favorite", &DocumentSummary::favorite);
    py::class_<DocumentDetail, DocumentSummary>(module, "DocumentDetail")
        .def_readonly("body_md", &DocumentDetail::body_md)
        .def_readonly("body_sha256", &DocumentDetail::body_sha256)
        .def_readonly("revision", &DocumentDetail::revision);
    py::class_<DocumentPage>(module, "DocumentPage")
        .def_readonly("items", &DocumentPage::items)
        .def_readonly("cursor", &DocumentPage::cursor)
        .def_readonly("content_epoch", &DocumentPage::content_epoch);
    py::class_<EditToken>(module, "EditToken")
        .def(py::init<std::string, std::int64_t>(), py::arg("edit_session_id"), py::arg("edit_seq"))
        .def_readonly("edit_session_id", &EditToken::edit_session_id)
        .def_readonly("edit_seq", &EditToken::edit_seq);
    py::class_<DraftSummary>(module, "DraftSummary")
        .def_readonly("uuid", &DraftSummary::uuid)
        .def_readonly("title", &DraftSummary::title)
        .def_readonly("base_revision", &DraftSummary::base_revision)
        .def_readonly("edit_token", &DraftSummary::edit_token)
        .def_readonly("viewport", &DraftSummary::viewport)
        .def_readonly("updated_at", &DraftSummary::updated_at);
    py::class_<ReadResult>(module, "ReadResult")
        .def_readonly("uuid", &ReadResult::uuid)
        .def_readonly("last_read_at", &ReadResult::last_read_at)
        .def_readonly("content_epoch", &ReadResult::content_epoch);
    py::class_<SaveResult>(module, "SaveResult")
        .def_readonly("uuid", &SaveResult::uuid)
        .def_readonly("revision", &SaveResult::revision)
        .def_readonly("edit_token", &SaveResult::edit_token)
        .def_readonly("saved_at", &SaveResult::saved_at)
        .def_readonly("version_created", &SaveResult::version_created)
        .def_readonly("content_epoch", &SaveResult::content_epoch);
    py::class_<BatchFailure>(module, "BatchFailure")
        .def_readonly("code", &BatchFailure::code)
        .def_readonly("message_key", &BatchFailure::message_key)
        .def_readonly("retryable", &BatchFailure::retryable)
        .def_readonly("operation_id", &BatchFailure::operation_id);
    py::class_<BatchResult>(module, "BatchResult")
        .def_readonly("changed_uuids", &BatchResult::changed_uuids)
        .def_readonly("unchanged_uuids", &BatchResult::unchanged_uuids)
        .def_readonly("error", &BatchResult::error)
        .def_readonly("content_epoch", &BatchResult::content_epoch);
    using Release = py::call_guard<py::gil_scoped_release>;
    py::class_<AssetRef>(module, "AssetRef")
        .def_readonly("uuid", &AssetRef::uuid)
        .def_readonly("uri", &AssetRef::uri)
        .def_readonly("lease_id", &AssetRef::lease_id);
    py::class_<Asset>(module, "Asset")
        .def(py::init<LibrarySession &>(), py::keep_alive<1, 2>())
        .def("stage", &Asset::stage, py::arg("data"), py::arg("job_id"), Release())
        // 图片字节可能不是 UTF-8，只在重新取得 GIL 后创建 Python bytes。
        .def(
            "read",
            [](Asset &service, std::string uuid, std::string job) {
                std::pair<std::string, std::string> result;
                {
                    py::gil_scoped_release unlock;
                    result = service.read(std::move(uuid), std::move(job));
                }
                return py::make_tuple(result.first, py::bytes(result.second));
            },
            py::arg("uuid"), py::arg("job_id") = "")
        .def("collect", &Asset::collect, Release())
        .def("release_job", &Asset::release_job, py::arg("job_id"), Release());
    py::class_<Document>(module, "Document")
        .def(py::init<LibrarySession &>(), py::keep_alive<1, 2>())
        .def("create", &Document::create, py::arg("title").noconvert(),
             py::arg("category_uuid") = py::none(),
             py::arg("tag_uuids") = std::vector<std::string>{}, Release())
        .def("get", &Document::get, py::arg("uuid"), Release())
        .def("summaries", &Document::summaries, py::arg("uuids"), Release())
        .def("mark_read", &Document::mark_read, py::arg("uuid"), Release())
        .def("save", &Document::save, py::arg("uuid"), py::arg("expected_revision"),
             py::arg("markdown").noconvert(), py::arg("reason"), py::arg("edit_token"),
             py::arg("title") = py::none(), py::arg("asset_leases") = std::vector<std::string>{},
             Release())
        .def("put_draft", &Document::put_draft, py::arg("uuid"), py::arg("base_revision"),
             py::arg("token"), py::arg("markdown").noconvert(), py::arg("viewport"),
             py::arg("asset_leases") = std::vector<std::string>{}, Release())
        .def("list_drafts", &Document::list_drafts, Release())
        .def("preview_draft", &Document::preview_draft, py::arg("uuid"), py::arg("token"),
             Release())
        .def("resolve_draft", &Document::resolve_draft, py::arg("uuid"), py::arg("token"),
             py::arg("action"), py::arg("expected_revision"), Release())
        .def("discard_drafts", &Document::discard_drafts, py::arg("items"), Release())
        .def("list", &Document::list, py::arg("query") = ListQuery{}, Release())
        .def("change_tags", &Document::change_tags, py::arg("document_uuids"),
             py::arg("add_tag_uuids") = std::vector<std::string>{},
             py::arg("remove_tag_uuids") = std::vector<std::string>{},
             py::arg("expected_epoch") = py::none(), Release())
        .def("mutate_batch", &Document::mutate_batch, py::arg("uuids"), py::arg("action"),
             py::arg("value").noconvert() = py::none(), py::arg("expected_epoch") = py::none(),
             py::arg("category_uuid") = py::none(), Release());
}
