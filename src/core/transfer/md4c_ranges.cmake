# 仅为锁定版本的链接和图片补齐字节范围。原始归档、源码及许可证保持不变。
set(md_generated "${CMAKE_CURRENT_BINARY_DIR}/generated/md4c")
file(READ "${md_dir}/src/md4c.h" md_header)
file(READ "${md_dir}/src/md4c.c" md_source)
string(REPLACE "} MD_ATTRIBUTE;" "    MD_OFFSET begin, label_begin, label_end, end, dest_begin, dest_end;\n} MD_ATTRIBUTE;" md_header "${md_header}")
string(REPLACE "const CHAR* title, SZ title_size)" "const CHAR* title, SZ title_size, const MD_MARK* from, const MD_MARK* to)" md_source "${md_source}")
string(REPLACE "title_mark->prev));" "title_mark->prev, opener, closer));" md_source "${md_source}")
string(REPLACE "dest_size, TRUE, NULL, 0));" "dest_size, TRUE, NULL, 0, opener, closer));" md_source "${md_source}")
string(REPLACE "det.is_autolink = is_autolink;" [=[
    det.is_autolink = is_autolink;
    det.href.begin = from->beg;
    det.href.label_begin = from->end;
    det.href.label_end = to->beg;
    det.href.end = to->end;
    det.href.dest_begin = is_autolink ? from->end : (MD_OFFSET)(dest - ctx->text);
    det.href.dest_end = is_autolink ? to->beg : det.href.dest_begin + dest_size;
]=] md_source "${md_source}")
file(GENERATE OUTPUT "${md_generated}/md4c.h" CONTENT "${md_header}")
file(GENERATE OUTPUT "${md_generated}/md4c.c" CONTENT "${md_source}")
