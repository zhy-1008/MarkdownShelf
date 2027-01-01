"use strict";

// 线性图标沿用天蓝书架的工具分组，颜色跟随当前主题。
const toolPaths = {
    undo: "M9 5 3 11l6 6M4 11h10a6 6 0 0 1 6 6v2",
    redo: "m15 5 6 6-6 6M20 11H10a6 6 0 0 0-6 6v2",
    ul: "M4 6h1m-1 6h1m-1 6h1M9 6h12M9 12h12M9 18h12",
    ol: "M3 4h1v5M2 13q2-3 4 0l-4 5h4M10 6h11M10 12h11M10 18h11",
    task: "M4 4h16v16H4ZM8 12l3 3 5-6",
    quote: "M3 5h7v7l-4 6H4l3-6H3ZM14 5h7v7l-4 6h-2l3-6h-4Z",
    code: "m7 7-5 5 5 5M17 7l5 5-5 5M14 4l-4 16",
    table: "M3 4h18v16H3ZM3 9h18M3 14h18M9 9v11m6-11v11",
    image: "M3 4h18v16H3ZM3 16l5-5 5 5 3-3 5 5M16 8a1 1 0 1 0 2 0 1 1 0 1 0-2 0",
    document: "M10 13a5 5 0 0 0 7 0l3-3a5 5 0 0 0-7-7l-2 2M14 11a5 5 0 0 0-7 0l-3 3a5 5 0 0 0 7 7l2-2",
    external: "M13 3h8v8M21 3 10 14M10 5H4v15h15v-6",
    line: "M3 12h18",
};

// 工具栏只发布固定命令，不接收笔记 HTML。按下鼠标时保留原编辑选区。
function makeToolbar(run, focus) {
    const host = document.getElementById("tools");
    const panel = document.getElementById("menu");
    const i = VditorI18n;
    const buttons = new Map();
    const headings = Array.from({length: 6}, (_, n) => ["h" + (n + 1), "H" + (n + 1) + "　" + i["heading" + (n + 1)]]);
    const languages = ["cpp", "c", "python", "javascript", "sql", "bash", "cmake", "json", "xml", "yaml"];
    const menus = {
        headings: [["paragraph", "正文"], ...headings],
        code: [["copyCode", "复制当前代码块"], ["toggleNumbers", "切换行号"],
            ["code:", "纯文本"], ...languages.map(lang => ["code:" + lang, lang])],
        table: [["table", "插入表格"], ["table:addRow", i.insertRowBelow], ["table:addColumn", i.insertColumnRight],
            ["table:deleteRow", i["delete-row"]], ["table:deleteColumn", i["delete-column"]],
            ["table:left", i.alignLeft], ["table:center", i.alignCenter], ["table:right", i.alignRight]],
        more: [["unquote", "减少一级引用"], ["line", i.line]],
    };
    const items = [
        [["undo", i.undo, "Ctrl+Z"], ["redo", i.redo, "Ctrl+Y"]],
        [["headings", i.headings, "", "H ﹀"]],
        [["bold", i.bold, "Ctrl+B", "B"], ["italic", i.italic, "", "I"], ["strike", i.strike, "", "S"]],
        [["ul", i.list], ["ol", i["ordered-list"]], ["task", i.check], ["quote", "增加一级引用"]],
        [["inline", i["inline-code"], "", "`x`"], ["code", i.code], ["table", i.table],
            ["document", "插入内部链接"], ["external", "插入或编辑外部链接"],
            ["image", "插入本地图片"], ["more", i.more, "", "···"]],
    ];

    // 关闭弹层同时恢复展开状态，页面缩放和外部点击不遗留浮层。
    function close() {
        panel.hidden = true;
        for (const button of buttons.values()) {
            if (button.hasAttribute("aria-expanded")) button.setAttribute("aria-expanded", "false");
        }
    }

    // 菜单与图标按钮都以中文名称提供键盘提示，所有文字用纯文本设置。
    function buttonFor(key, label, shortcut, text) {
        const button = document.createElement("button");
        button.type = "button";
        button.dataset.cmd = key;
        button.setAttribute("aria-label", label);
        button.title = label + (shortcut ? "  " + shortcut : "");
        if (text) button.textContent = text;
        else {
            const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");
            const path = document.createElementNS(svg.namespaceURI, "path");
            svg.setAttribute("viewBox", "0 0 24 24");
            svg.setAttribute("aria-hidden", "true");
            path.setAttribute("d", toolPaths[key]);
            svg.append(path);
            button.append(svg);
        }
        button.onmousedown = event => event.preventDefault();
        button.onclick = () => {
            if (menus[key] && host.contains(button)) {
                const opened = button.getAttribute("aria-expanded") === "true";
                close();
                if (opened) return;
                button.setAttribute("aria-expanded", "true");
                panel.replaceChildren(...menus[key].map(([id, name]) => buttonFor(id, name, "", name)));
                panel.hidden = false;
                const box = button.getBoundingClientRect();
                panel.style.left = Math.max(4, Math.min(box.left, innerWidth - panel.offsetWidth - 4)) + "px";
                panel.style.top = box.bottom + "px";
                if (document.activeElement === button) panel.firstChild.focus();
            } else {
                close();
                run(key);
            }
        };
        return button;
    }

    for (const group of items) {
        const section = document.createElement("div");
        for (const item of group) {
            const button = buttonFor(...item);
            if (menus[item[0]]) {
                button.setAttribute("aria-haspopup", "true");
                button.setAttribute("aria-expanded", "false");
            }
            section.append(button);
            buttons.set(item[0], button);
        }
        host.append(section);
    }
    document.addEventListener("pointerdown", event => {
        if (!host.contains(event.target) && !panel.contains(event.target)) close();
    });
    window.addEventListener("resize", close);
    document.addEventListener("keydown", event => {
        if (!panel.hidden && event.key === "Escape") {
            close();
            focus();
            event.preventDefault();
        } else if (panel.contains(event.target) && ["ArrowUp", "ArrowDown"].includes(event.key)) {
            const next = event.key === "ArrowUp" ? event.target.previousSibling || panel.lastChild
                : event.target.nextSibling || panel.firstChild;
            next.focus();
            event.preventDefault();
        }
    });
    return buttons;
}

// 在离线副本的选区两端插入临时标记。仅当去掉标记能还原整篇原文时才采纳坐标。
function sourceSelection(pre, markdown, lute, selection) {
    if (!selection || !getSelection().rangeCount) return [0, 0];
    const range = getSelection().getRangeAt(0);
    const marker = "\uE000";
    if (pre.contains(range.commonAncestorContainer) && !markdown.includes(marker)) {
        const clone = pre.cloneNode(true);
        // 按原节点在父级中的位置找到对应副本，先插入终点避免改变起点偏移。
        function insert(node, offset) {
            const path = [];
            while (node !== pre) {
                path.push(Array.prototype.indexOf.call(node.parentNode.childNodes, node));
                node = node.parentNode;
            }
            const target = path.reverse().reduce((item, i) => item.childNodes[i], clone);
            const point = document.createRange();
            point.setStart(target, offset);
            point.collapse(true);
            point.insertNode(document.createTextNode(marker));
        }
        insert(range.endContainer, range.endOffset);
        insert(range.startContainer, range.startOffset);
        const marked = lute.VditorIRDOM2Md(clone.innerHTML);
        const clean = marked.replaceAll(marker, "");
        const first = marked.indexOf(marker), last = marked.lastIndexOf(marker);
        if ((clean === markdown || clean === markdown + "\n") && first >= 0 && last > first) {
            const result = [first, last - 1];
            if (validPosition(markdown, result)) return result;
        }
    }
    // 表格会随标记自动补齐列宽，此时改按原单元格在 DOM 中的顺序定位。
    return irOffsets(pre, markdown).toSource(selection);
}

// 通过实际文本节点的顺序匹配隐藏标记和正文，跨过 DOM 没有表示的块分隔及列表前缀。
function irOffsets(pre, markdown) {
    const walker = document.createTreeWalker(pre, NodeFilter.SHOW_TEXT);
    let source = 0, rendered = 0;
    const parts = [];
    for (let node = walker.nextNode(); node; node = walker.nextNode()) {
        const value = node.data;
        const content = value.replace(/^\u200b+/, "");
        const pos = content ? markdown.indexOf(content, source) : -1;
        if (pos >= 0) {
            parts.push([pos, rendered + value.length - content.length, content.length]);
            source = pos + content.length;
        }
        rendered += value.length;
    }
    // 起点靠右，尾端靠左，避免相邻 DOM 块共享同一渲染偏移时选中额外换行。
    function convert(range, index) {
        if (!range || !parts.length) return [0, 0];
        return range.map((offset, edge) => {
            for (const part of parts) {
                const delta = offset - part[index];
                if (delta < part[2] || (delta === part[2] && edge && range[0] !== range[1])) {
                    return part[1 - index] + Math.max(0, delta);
                }
            }
            const tail = parts.at(-1);
            return tail[1 - index] + tail[2];
        });
    }
    return {toSource: range => convert(range, 1), toIR: range => convert(range, 0)};
}
