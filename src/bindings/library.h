#pragma once

#include <pybind11/pybind11.h>

// 在已持有 GIL 的扩展初始化线程上注册库服务及其结构化错误。
void bind_library(pybind11::module_ &module);

// 注册文档服务、查询与不可变结果值。
void bind_documents(pybind11::module_ &module);

// 注册分类管理和库排序服务。
void bind_taxonomy(pybind11::module_ &module);

// 注册全文查询的值类型与可跨线程取消的服务。
void bind_search(pybind11::module_ &module);

// 注册导入导出服务和无连接的计划值。
void bind_transfer(pybind11::module_ &module);
