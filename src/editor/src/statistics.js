"use strict";

// 只扫描当前 Markdown 原文。一个汉字计一字，其他连续字母或数字计一词，组合标记延续原词。
function statistics(text, state = {}) {
    let {words = 0, characters = 0, lines = 1, inWord = false} = state;
    for (const point of text) {
        characters++;
        if (point === "\n") lines++;
        if (/\p{Script=Han}/u.test(point)) {
            words++;
            inWord = false;
        } else if (/[\p{L}\p{N}]/u.test(point)) {
            if (!inWord) words++;
            inWord = true;
        } else if (!/[\p{M}_]/u.test(point)) {
            inWord = false;
        }
    }
    state.inWord = inWord;
    return {words, characters, lines};
}

if (typeof module !== "undefined") module.exports = {statistics};
