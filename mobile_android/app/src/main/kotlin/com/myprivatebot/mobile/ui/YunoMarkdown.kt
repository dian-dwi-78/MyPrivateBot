package com.myprivatebot.mobile.ui

import android.content.ClipData
import android.content.ClipboardManager
import android.content.Context
import androidx.compose.foundation.BorderStroke
import androidx.compose.foundation.background
import androidx.compose.foundation.border
import androidx.compose.foundation.clickable
import androidx.compose.foundation.horizontalScroll
import androidx.compose.foundation.layout.Arrangement
import androidx.compose.foundation.layout.Box
import androidx.compose.foundation.layout.Column
import androidx.compose.foundation.layout.IntrinsicSize
import androidx.compose.foundation.layout.Row
import androidx.compose.foundation.layout.Spacer
import androidx.compose.foundation.layout.fillMaxHeight
import androidx.compose.foundation.layout.fillMaxWidth
import androidx.compose.foundation.layout.height
import androidx.compose.foundation.layout.padding
import androidx.compose.foundation.layout.size
import androidx.compose.foundation.layout.width
import androidx.compose.foundation.layout.widthIn
import androidx.compose.foundation.rememberScrollState
import androidx.compose.foundation.shape.RoundedCornerShape
import androidx.compose.foundation.text.selection.SelectionContainer
import androidx.compose.material3.HorizontalDivider
import androidx.compose.material3.Icon
import androidx.compose.material3.Surface
import androidx.compose.material3.Text
import androidx.compose.runtime.Composable
import androidx.compose.runtime.remember
import androidx.compose.ui.Alignment
import androidx.compose.ui.Modifier
import androidx.compose.ui.graphics.Color
import androidx.compose.ui.platform.LocalContext
import androidx.compose.ui.res.painterResource
import androidx.compose.ui.text.AnnotatedString
import androidx.compose.ui.text.LinkAnnotation
import androidx.compose.ui.text.SpanStyle
import androidx.compose.ui.text.TextLinkStyles
import androidx.compose.ui.text.buildAnnotatedString
import androidx.compose.ui.text.font.FontFamily
import androidx.compose.ui.text.font.FontStyle
import androidx.compose.ui.text.font.FontWeight
import androidx.compose.ui.text.style.TextDecoration
import androidx.compose.ui.unit.TextUnit
import androidx.compose.ui.unit.dp
import androidx.compose.ui.unit.sp
import com.myprivatebot.mobile.R
import com.myprivatebot.mobile.ui.theme.YunoPalette

internal sealed class MarkdownBlock {
    data class Heading(val level: Int, val text: String) : MarkdownBlock()
    data class Paragraph(val text: String) : MarkdownBlock()
    data class BulletItem(val indentLevel: Int, val marker: String, val text: String) : MarkdownBlock()
    data class NumberedItem(val indentLevel: Int, val number: String, val text: String) : MarkdownBlock()
    data class BlockQuote(val lines: List<String>) : MarkdownBlock()
    data class CodeBlock(val lang: String, val code: String) : MarkdownBlock()
    data class Table(val headers: List<String>, val rows: List<List<String>>) : MarkdownBlock()
    data object HorizontalRule : MarkdownBlock()
}

private val FENCE_OPEN_REGEX = Regex("^\\s*(`{3,})([a-zA-Z0-9_+#.-]*)\\s*$")
private val HEADING_REGEX = Regex("^\\s{0,3}(#{1,4})\\s+(.+?)\\s*#*\\s*$")
private val HR_REGEX = Regex("^\\s{0,3}([-*_])(?:\\s*\\1){2,}\\s*$")
private val CHECKBOX_BULLET_REGEX = Regex("^([ \\t]*)[-*+]\\s+\\[([ xX])]\\s+(.*)$")
private val BULLET_REGEX = Regex("^([ \\t]*)[-*+•]\\s+(.+)$")
private val NUMBERED_REGEX = Regex("^([ \\t]*)(\\d+[.)])\\s+(.+)$")
private val BLOCKQUOTE_REGEX = Regex("^\\s*>\\s?(.*)$")
private val TABLE_SEP_REGEX = Regex("^\\s*\\|?\\s*:?-{2,}:?\\s*(?:\\|\\s*:?-{2,}:?\\s*)*\\|?\\s*$")
private val LINK_PLAIN_REGEX = Regex("\\[([^\\]\\n]+)]\\(([^)\\n]+)\\)")

private fun computeIndentLevel(leadingWhitespace: String): Int {
    var spaces = 0
    for (ch in leadingWhitespace) {
        spaces += if (ch == '\t') 2 else 1
    }
    return (spaces / 2).coerceIn(0, 3)
}

private fun isTableSeparatorLine(line: String): Boolean {
    if (!line.contains('|') && !line.trim().startsWith("-")) return false
    if (!line.contains('|')) return false
    return TABLE_SEP_REGEX.matches(line)
}

private fun splitTableRow(line: String): List<String> {
    var trimmed = line.trim()
    if (trimmed.startsWith("|")) trimmed = trimmed.drop(1)
    if (trimmed.endsWith("|")) trimmed = trimmed.dropLast(1)
    return trimmed.split('|').map { it.trim() }
}

private fun isBlockStarter(lines: List<String>, idx: Int): Boolean {
    val line = lines[idx]
    if (line.isBlank()) return true
    if (FENCE_OPEN_REGEX.matches(line)) return true
    if (HR_REGEX.matches(line)) return true
    if (HEADING_REGEX.matches(line)) return true
    if (CHECKBOX_BULLET_REGEX.matches(line)) return true
    if (BULLET_REGEX.matches(line)) return true
    if (NUMBERED_REGEX.matches(line)) return true
    if (BLOCKQUOTE_REGEX.matches(line)) return true
    if (idx + 1 < lines.size && line.contains('|') && isTableSeparatorLine(lines[idx + 1])) return true
    return false
}

internal fun parseMarkdownBlocks(raw: String): List<MarkdownBlock> {
    val normalized = raw.replace("\r\n", "\n").replace('\r', '\n')
    val lines = normalized.split('\n')
    val blocks = mutableListOf<MarkdownBlock>()
    var i = 0

    while (i < lines.size) {
        val line = lines[i]
        if (line.isBlank()) {
            i++
            continue
        }

        val fenceOpen = FENCE_OPEN_REGEX.matchEntire(line)
        if (fenceOpen != null) {
            val fenceChars = fenceOpen.groupValues[1]
            val lang = fenceOpen.groupValues[2]
            val codeLines = mutableListOf<String>()
            i++
            val closeRegex = Regex("^\\s*`{${fenceChars.length},}\\s*$")
            while (i < lines.size && !closeRegex.matches(lines[i])) {
                codeLines.add(lines[i])
                i++
            }
            if (i < lines.size) i++
            blocks.add(MarkdownBlock.CodeBlock(lang = lang, code = codeLines.joinToString("\n").trimEnd()))
            continue
        }

        if (HR_REGEX.matches(line)) {
            blocks.add(MarkdownBlock.HorizontalRule)
            i++
            continue
        }

        val heading = HEADING_REGEX.matchEntire(line)
        if (heading != null) {
            blocks.add(
                MarkdownBlock.Heading(
                    level = heading.groupValues[1].length.coerceIn(1, 4),
                    text = heading.groupValues[2].trim(),
                )
            )
            i++
            continue
        }

        if (i + 1 < lines.size && line.contains('|') && isTableSeparatorLine(lines[i + 1])) {
            val headers = splitTableRow(line)
            i += 2
            val rows = mutableListOf<List<String>>()
            while (i < lines.size && lines[i].isNotBlank() && lines[i].contains('|')) {
                rows.add(splitTableRow(lines[i]))
                i++
            }
            blocks.add(MarkdownBlock.Table(headers = headers, rows = rows))
            continue
        }

        val checkboxBullet = CHECKBOX_BULLET_REGEX.matchEntire(line)
        if (checkboxBullet != null) {
            val indent = computeIndentLevel(checkboxBullet.groupValues[1])
            val checked = checkboxBullet.groupValues[2].equals("x", ignoreCase = true)
            val sb = StringBuilder(checkboxBullet.groupValues[3].trim())
            i++
            while (i < lines.size && lines[i].isNotBlank() && !isBlockStarter(lines, i) && lines[i].startsWith(" ")) {
                sb.append(' ').append(lines[i].trim())
                i++
            }
            blocks.add(
                MarkdownBlock.BulletItem(
                    indentLevel = indent,
                    marker = if (checked) "☑" else "☐",
                    text = sb.toString(),
                )
            )
            continue
        }

        val bullet = BULLET_REGEX.matchEntire(line)
        if (bullet != null) {
            val indent = computeIndentLevel(bullet.groupValues[1])
            val sb = StringBuilder(bullet.groupValues[2].trim())
            i++
            while (i < lines.size && lines[i].isNotBlank() && !isBlockStarter(lines, i) && lines[i].startsWith(" ")) {
                sb.append(' ').append(lines[i].trim())
                i++
            }
            val marker = when (indent) {
                0 -> "•"
                1 -> "◦"
                else -> "▪"
            }
            blocks.add(MarkdownBlock.BulletItem(indentLevel = indent, marker = marker, text = sb.toString()))
            continue
        }

        val numbered = NUMBERED_REGEX.matchEntire(line)
        if (numbered != null) {
            val indent = computeIndentLevel(numbered.groupValues[1])
            val number = numbered.groupValues[2]
            val sb = StringBuilder(numbered.groupValues[3].trim())
            i++
            while (i < lines.size && lines[i].isNotBlank() && !isBlockStarter(lines, i) && lines[i].startsWith(" ")) {
                sb.append(' ').append(lines[i].trim())
                i++
            }
            blocks.add(MarkdownBlock.NumberedItem(indentLevel = indent, number = number, text = sb.toString()))
            continue
        }

        val quoteMatch = BLOCKQUOTE_REGEX.matchEntire(line)
        if (quoteMatch != null) {
            val quoteLines = mutableListOf<String>()
            while (i < lines.size) {
                val qm = BLOCKQUOTE_REGEX.matchEntire(lines[i]) ?: break
                quoteLines.add(qm.groupValues[1])
                i++
            }
            blocks.add(MarkdownBlock.BlockQuote(quoteLines))
            continue
        }

        val paraLines = mutableListOf<String>()
        while (i < lines.size && !isBlockStarter(lines, i)) {
            paraLines.add(lines[i].trimEnd())
            i++
        }
        if (paraLines.isNotEmpty()) {
            blocks.add(MarkdownBlock.Paragraph(paraLines.joinToString("\n")))
        } else {
            i++
        }
    }

    return blocks
}

internal fun stripMarkdownToPlainText(raw: String): String {
    if (raw.isBlank()) return ""
    val normalized = raw.replace("\r\n", "\n").replace('\r', '\n')
    val cleanedLines = normalized.lines().mapNotNull { line ->
        val trimmed = line.trim()
        if (trimmed.isEmpty()) return@mapNotNull null
        if (FENCE_OPEN_REGEX.matches(trimmed) || HR_REGEX.matches(trimmed)) return@mapNotNull null
        var s = trimmed
        s = s.replace(Regex("^#{1,6}\\s+"), "")
        s = s.replace(Regex("^>\\s?"), "")
        s = s.replace(Regex("^[-*+]\\s+\\[[ xX]]\\s+"), "• ")
        s = s.replace(Regex("^[-*+]\\s+"), "• ")
        s = LINK_PLAIN_REGEX.replace(s, "$1")
        s = s.replace("***", "").replace("**", "").replace("~~", "").replace("`", "")
        s = s.replace(Regex("(?<![\\w*])\\*([^\\n*]+)\\*(?![\\w*])"), "$1")
        s.trim().ifEmpty { null }
    }
    return cleanedLines.joinToString(" ").replace(Regex("\\s+"), " ").trim()
}

private fun findClosingParenBalanced(text: String, openParenIdx: Int): Int {
    var depth = 0
    var i = openParenIdx
    while (i < text.length) {
        when (text[i]) {
            '\n' -> return -1
            '(' -> depth++
            ')' -> {
                depth--
                if (depth == 0) return i
            }
        }
        i++
    }
    return -1
}

private fun findDelimiterOnSameLine(text: String, delim: String, startIdx: Int): Int {
    val nl = text.indexOf('\n', startIdx)
    val end = text.indexOf(delim, startIdx)
    if (end == -1) return -1
    if (nl != -1 && end > nl) return -1
    return end
}

internal fun AnnotatedString.Builder.appendInlineMarkdown(
    text: String,
    pal: YunoPalette,
    baseColor: Color = pal.textPrimary,
    depth: Int = 0,
) {
    if (depth > 5) {
        append(text)
        return
    }
    var i = 0
    while (i < text.length) {
        val ch = text[i]

        if (ch == '\\' && i + 1 < text.length && text[i + 1] in charArrayOf('*', '_', '`', '[', ']', '~', '\\')) {
            append(text[i + 1])
            i += 2
            continue
        }

        if (ch == '`') {
            var tickCount = 1
            while (i + tickCount < text.length && text[i + tickCount] == '`') tickCount++
            val delim = "`".repeat(tickCount)
            val end = findDelimiterOnSameLine(text, delim, i + tickCount)
            if (end > i + tickCount) {
                pushStyle(
                    SpanStyle(
                        fontFamily = FontFamily.Monospace,
                        background = pal.codeBg,
                        color = pal.accent,
                    )
                )
                append(text.substring(i + tickCount, end))
                pop()
                i = end + tickCount
                continue
            }
        }

        if (ch == '[') {
            val closeBracket = findDelimiterOnSameLine(text, "]", i + 1)
            if (closeBracket > i + 1 && closeBracket + 1 < text.length && text[closeBracket + 1] == '(') {
                val closeParen = findClosingParenBalanced(text, closeBracket + 1)
                if (closeParen > closeBracket + 2) {
                    val label = text.substring(i + 1, closeBracket)
                    val url = text.substring(closeBracket + 2, closeParen).trim()
                    val isWebUrl = url.startsWith("http://", ignoreCase = true) ||
                        url.startsWith("https://", ignoreCase = true)
                    val isFileRef = url.startsWith("file://", ignoreCase = true)
                    if (isWebUrl) {
                        pushLink(
                            LinkAnnotation.Url(
                                url = url,
                                styles = TextLinkStyles(
                                    style = SpanStyle(
                                        color = pal.accent,
                                        textDecoration = TextDecoration.Underline,
                                        fontWeight = FontWeight.Medium,
                                    )
                                ),
                            )
                        )
                        appendInlineMarkdown(label, pal, pal.accent, depth + 1)
                        pop()
                    } else {
                        pushStyle(
                            SpanStyle(
                                color = pal.accent,
                                fontWeight = FontWeight.Medium,
                                fontFamily = if (isFileRef && label.contains('.')) FontFamily.Monospace else null,
                                background = if (isFileRef) pal.codeBg else Color.Unspecified,
                            )
                        )
                        append(label)
                        pop()
                    }
                    i = closeParen + 1
                    continue
                }
            }
        }

        if (text.startsWith("***", i)) {
            val end = findDelimiterOnSameLine(text, "***", i + 3)
            if (end > i + 3) {
                pushStyle(SpanStyle(fontWeight = FontWeight.Bold, fontStyle = FontStyle.Italic, color = baseColor))
                appendInlineMarkdown(text.substring(i + 3, end), pal, baseColor, depth + 1)
                pop()
                i = end + 3
                continue
            }
        }

        if (text.startsWith("**", i)) {
            val end = findDelimiterOnSameLine(text, "**", i + 2)
            if (end > i + 2) {
                pushStyle(SpanStyle(fontWeight = FontWeight.Bold, color = baseColor))
                appendInlineMarkdown(text.substring(i + 2, end), pal, baseColor, depth + 1)
                pop()
                i = end + 2
                continue
            }
        }

        if (text.startsWith("__", i)) {
            val boundaryBefore = i == 0 || !text[i - 1].isLetterOrDigit()
            if (boundaryBefore) {
                val end = findDelimiterOnSameLine(text, "__", i + 2)
                val boundaryAfter = end > i + 2 &&
                    !text[end - 1].isWhitespace() &&
                    (end + 2 == text.length || !text[end + 2].isLetterOrDigit())
                if (boundaryAfter) {
                    pushStyle(SpanStyle(fontWeight = FontWeight.Bold, color = baseColor))
                    appendInlineMarkdown(text.substring(i + 2, end), pal, baseColor, depth + 1)
                    pop()
                    i = end + 2
                    continue
                }
            }
        }

        if (text.startsWith("~~", i)) {
            val end = findDelimiterOnSameLine(text, "~~", i + 2)
            if (end > i + 2) {
                pushStyle(SpanStyle(textDecoration = TextDecoration.LineThrough, color = pal.textSecondary))
                appendInlineMarkdown(text.substring(i + 2, end), pal, pal.textSecondary, depth + 1)
                pop()
                i = end + 2
                continue
            }
        }

        if (ch == '*' && i + 1 < text.length && !text[i + 1].isWhitespace() && text[i + 1] != '*') {
            var end = i + 1
            while (end < text.length) {
                if (text[end] == '\n') {
                    end = -1
                    break
                }
                if (text[end] == '*' && text[end - 1] != '\\' && !text[end - 1].isWhitespace() && !text.startsWith("**", end)) {
                    break
                }
                end++
            }
            if (end in (i + 1) until text.length) {
                pushStyle(SpanStyle(fontStyle = FontStyle.Italic, color = pal.italicText))
                appendInlineMarkdown(text.substring(i + 1, end), pal, pal.italicText, depth + 1)
                pop()
                i = end + 1
                continue
            }
        }

        if (ch == '_' && i + 1 < text.length && !text[i + 1].isWhitespace() && text[i + 1] != '_') {
            val boundaryBefore = i == 0 || !text[i - 1].isLetterOrDigit()
            if (boundaryBefore) {
                val end = findDelimiterOnSameLine(text, "_", i + 1)
                val boundaryAfter = end > i + 1 &&
                    !text[end - 1].isWhitespace() &&
                    (end + 1 == text.length || !text[end + 1].isLetterOrDigit())
                if (boundaryAfter) {
                    pushStyle(SpanStyle(fontStyle = FontStyle.Italic, color = pal.italicText))
                    appendInlineMarkdown(text.substring(i + 1, end), pal, pal.italicText, depth + 1)
                    pop()
                    i = end + 1
                    continue
                }
            }
        }

        append(ch)
        i++
    }
}

internal fun formatInlineMarkdown(
    text: String,
    pal: YunoPalette,
    baseColor: Color = pal.textPrimary,
): AnnotatedString = buildAnnotatedString {
    appendInlineMarkdown(text, pal, baseColor)
}

internal fun copyTextToClipboard(context: Context, label: String, text: String) {
    val cm = context.getSystemService(ClipboardManager::class.java)
    cm?.setPrimaryClip(ClipData.newPlainText(label, text))
}

@Composable
internal fun YunoMarkdownContent(
    text: String,
    pal: YunoPalette,
    modifier: Modifier = Modifier,
    bodyFontSize: TextUnit = 14.sp,
    bodyLineHeight: TextUnit = 21.sp,
    textColor: Color = pal.textPrimary,
    selectable: Boolean = true,
) {
    val blocks = remember(text) { parseMarkdownBlocks(text) }
    val content: @Composable () -> Unit = {
        YunoMarkdownBlockList(
            blocks = blocks,
            pal = pal,
            modifier = modifier,
            bodyFontSize = bodyFontSize,
            bodyLineHeight = bodyLineHeight,
            textColor = textColor,
        )
    }
    if (selectable) {
        SelectionContainer { content() }
    } else {
        content()
    }
}

@Composable
private fun YunoMarkdownBlockList(
    blocks: List<MarkdownBlock>,
    pal: YunoPalette,
    modifier: Modifier = Modifier,
    bodyFontSize: TextUnit,
    bodyLineHeight: TextUnit,
    textColor: Color,
) {
    val context = LocalContext.current

    Column(
        modifier = modifier.fillMaxWidth(),
        verticalArrangement = Arrangement.spacedBy(6.dp),
    ) {
        blocks.forEachIndexed { idx, block ->
            when (block) {
                is MarkdownBlock.Heading -> {
                    if (idx > 0) Spacer(Modifier.height(4.dp))
                    val size = when (block.level) {
                        1 -> (bodyFontSize.value + 3.5f).sp
                        2 -> (bodyFontSize.value + 2f).sp
                        3 -> (bodyFontSize.value + 1f).sp
                        else -> bodyFontSize
                    }
                    val lh = (size.value * 1.38f).sp
                    Text(
                        text = formatInlineMarkdown(block.text, pal, textColor),
                        fontSize = size,
                        lineHeight = lh,
                        fontWeight = FontWeight.Bold,
                        color = textColor,
                    )
                }

                is MarkdownBlock.Paragraph -> {
                    Text(
                        text = formatInlineMarkdown(block.text, pal, textColor),
                        fontSize = bodyFontSize,
                        lineHeight = bodyLineHeight,
                        color = textColor,
                    )
                }

                is MarkdownBlock.BulletItem -> {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(start = (block.indentLevel * 14).dp),
                        verticalAlignment = Alignment.Top,
                    ) {
                        Text(
                            text = block.marker,
                            fontSize = bodyFontSize,
                            lineHeight = bodyLineHeight,
                            fontWeight = FontWeight.Bold,
                            color = pal.accent,
                            modifier = Modifier.width(18.dp),
                        )
                        Text(
                            text = formatInlineMarkdown(block.text, pal, textColor),
                            fontSize = bodyFontSize,
                            lineHeight = bodyLineHeight,
                            color = textColor,
                            modifier = Modifier.weight(1f),
                        )
                    }
                }

                is MarkdownBlock.NumberedItem -> {
                    Row(
                        modifier = Modifier
                            .fillMaxWidth()
                            .padding(start = (block.indentLevel * 14).dp),
                        verticalAlignment = Alignment.Top,
                    ) {
                        Text(
                            text = block.number,
                            fontSize = bodyFontSize,
                            lineHeight = bodyLineHeight,
                            fontWeight = FontWeight.SemiBold,
                            color = pal.accent,
                            modifier = Modifier.widthIn(min = 22.dp).padding(end = 6.dp),
                        )
                        Text(
                            text = formatInlineMarkdown(block.text, pal, textColor),
                            fontSize = bodyFontSize,
                            lineHeight = bodyLineHeight,
                            color = textColor,
                            modifier = Modifier.weight(1f),
                        )
                    }
                }

                is MarkdownBlock.BlockQuote -> {
                    val alertTag = block.lines.firstOrNull()?.trim()?.let { first ->
                        Regex("^\\[!(NOTE|TIP|IMPORTANT|WARNING|CAUTION)]$").matchEntire(first)?.groupValues?.get(1)
                    }
                    val displayLines = if (alertTag != null) block.lines.drop(1) else block.lines
                    val accentBar = when (alertTag) {
                        "WARNING", "CAUTION" -> pal.dangerText
                        "TIP" -> pal.okText
                        else -> pal.accent
                    }
                    Surface(
                        color = pal.cardAltBg,
                        shape = RoundedCornerShape(10.dp),
                        border = BorderStroke(1.dp, pal.border),
                        modifier = Modifier.fillMaxWidth(),
                    ) {
                        Row(modifier = Modifier.height(IntrinsicSize.Min)) {
                            Box(
                                modifier = Modifier
                                    .width(3.dp)
                                    .fillMaxHeight()
                                    .background(accentBar),
                            )
                            Column(
                                modifier = Modifier.padding(horizontal = 10.dp, vertical = 8.dp),
                                verticalArrangement = Arrangement.spacedBy(3.dp),
                            ) {
                                if (alertTag != null) {
                                    Text(
                                        text = alertTag,
                                        fontSize = 11.sp,
                                        fontWeight = FontWeight.Bold,
                                        color = accentBar,
                                    )
                                }
                                if (displayLines.isNotEmpty()) {
                                    Text(
                                        text = formatInlineMarkdown(displayLines.joinToString("\n"), pal, textColor),
                                        fontSize = (bodyFontSize.value - 0.5f).sp,
                                        lineHeight = (bodyLineHeight.value - 1f).sp,
                                        color = textColor,
                                    )
                                }
                            }
                        }
                    }
                }

                is MarkdownBlock.CodeBlock -> {
                    Column(
                        modifier = Modifier
                            .fillMaxWidth()
                            .background(pal.codeBg, RoundedCornerShape(12.dp))
                            .border(1.dp, pal.border, RoundedCornerShape(12.dp)),
                    ) {
                        Row(
                            modifier = Modifier
                                .fillMaxWidth()
                                .background(
                                    pal.codeHeaderBg,
                                    RoundedCornerShape(topStart = 12.dp, topEnd = 12.dp),
                                )
                                .padding(horizontal = 11.dp, vertical = 6.dp),
                            horizontalArrangement = Arrangement.SpaceBetween,
                            verticalAlignment = Alignment.CenterVertically,
                        ) {
                            Text(
                                text = block.lang.ifBlank { "code" }.uppercase(),
                                fontSize = 10.5.sp,
                                color = pal.textSecondary,
                                fontWeight = FontWeight.Medium,
                            )
                            Row(
                                verticalAlignment = Alignment.CenterVertically,
                                horizontalArrangement = Arrangement.spacedBy(4.dp),
                                modifier = Modifier.clickable {
                                    copyTextToClipboard(context, "code", block.code)
                                },
                            ) {
                                Icon(
                                    painter = painterResource(R.drawable.ic_vec_copy),
                                    contentDescription = "Salin kode",
                                    tint = pal.accent,
                                    modifier = Modifier.size(13.dp),
                                )
                                Text("Salin", fontSize = 11.sp, color = pal.accent)
                            }
                        }
                        Text(
                            text = block.code,
                            fontFamily = FontFamily.Monospace,
                            fontSize = 12.sp,
                            lineHeight = 17.sp,
                            color = pal.textPrimary,
                            modifier = Modifier
                                .horizontalScroll(rememberScrollState())
                                .padding(11.dp),
                        )
                    }
                }

                is MarkdownBlock.Table -> {
                    val colCount = maxOf(block.headers.size, block.rows.maxOfOrNull { it.size } ?: 0)
                    if (colCount > 0) {
                        Surface(
                            color = pal.cardBg,
                            shape = RoundedCornerShape(10.dp),
                            border = BorderStroke(1.dp, pal.border),
                            modifier = Modifier.fillMaxWidth(),
                        ) {
                            Column(
                                modifier = Modifier.horizontalScroll(rememberScrollState()),
                            ) {
                                Row(
                                    modifier = Modifier
                                        .background(pal.cardAltBg)
                                        .padding(horizontal = 10.dp, vertical = 7.dp),
                                    horizontalArrangement = Arrangement.spacedBy(12.dp),
                                ) {
                                    for (c in 0 until colCount) {
                                        Text(
                                            text = formatInlineMarkdown(block.headers.getOrElse(c) { "" }, pal, textColor),
                                            fontSize = 12.sp,
                                            fontWeight = FontWeight.SemiBold,
                                            color = textColor,
                                            modifier = Modifier.widthIn(min = 84.dp, max = 200.dp),
                                        )
                                    }
                                }
                                HorizontalDivider(thickness = 1.dp, color = pal.border)
                                block.rows.forEachIndexed { rIdx, rowCells ->
                                    Row(
                                        modifier = Modifier.padding(horizontal = 10.dp, vertical = 6.dp),
                                        horizontalArrangement = Arrangement.spacedBy(12.dp),
                                    ) {
                                        for (c in 0 until colCount) {
                                            Text(
                                                text = formatInlineMarkdown(rowCells.getOrElse(c) { "" }, pal, textColor),
                                                fontSize = 12.sp,
                                                lineHeight = 17.sp,
                                                color = textColor,
                                                modifier = Modifier.widthIn(min = 84.dp, max = 200.dp),
                                            )
                                        }
                                    }
                                    if (rIdx < block.rows.lastIndex) {
                                        HorizontalDivider(thickness = 0.5.dp, color = pal.border)
                                    }
                                }
                            }
                        }
                    }
                }

                MarkdownBlock.HorizontalRule -> {
                    HorizontalDivider(
                        modifier = Modifier.padding(vertical = 4.dp),
                        thickness = 1.dp,
                        color = pal.border,
                    )
                }
            }
        }
    }
}
