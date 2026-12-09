package com.waternet.backend.report.service;

import com.waternet.backend.common.BusinessException;
import com.waternet.backend.common.ErrorCode;
import com.waternet.backend.report.dto.ReportContent;
import lombok.extern.slf4j.Slf4j;
import org.apache.pdfbox.pdmodel.PDDocument;
import org.apache.pdfbox.pdmodel.PDPage;
import org.apache.pdfbox.pdmodel.PDPageContentStream;
import org.apache.pdfbox.pdmodel.common.PDRectangle;
import org.apache.pdfbox.pdmodel.font.PDType0Font;
import org.apache.poi.ss.usermodel.BorderStyle;
import org.apache.poi.ss.usermodel.CellStyle;
import org.apache.poi.ss.usermodel.FillPatternType;
import org.apache.poi.ss.usermodel.Font;
import org.apache.poi.ss.usermodel.HorizontalAlignment;
import org.apache.poi.ss.usermodel.IndexedColors;
import org.apache.poi.ss.usermodel.Row;
import org.apache.poi.ss.usermodel.Sheet;
import org.apache.poi.ss.usermodel.Workbook;
import org.apache.poi.xssf.usermodel.XSSFWorkbook;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.stereotype.Service;

import java.io.ByteArrayOutputStream;
import java.io.File;
import java.io.IOException;
import java.math.BigDecimal;
import java.math.RoundingMode;
import java.time.format.DateTimeFormatter;
import java.util.ArrayList;
import java.util.List;

/**
 * 报表导出：Excel（Apache POI）与 PDF（Apache PDFBox）。
 *
 * <h2>为什么 PDF 要单独处理字体</h2>
 * <p>PDF 标准 14 字体不含中文字形，<b>不内嵌中文字体的话导出的 PDF 里中文全是方块</b>。
 * 这里从操作系统字体目录加载黑体（{@code simhei.ttf}）并内嵌进文档，
 * 所以 PDF 文件会比纯西文的大一些，这是必须付出的代价。</p>
 *
 * <p>字体路径可用配置项 {@code report.pdf.font-path} 覆盖；
 * 找不到任何候选中文字体时会抛异常而不是静默产出乱码文件。</p>
 */
@Slf4j
@Service
public class ReportExportService {

    /** 候选中文字体（纯 TTF，PDFBox 可直接加载；TTC 需要额外处理，故不列入） */
    private static final String[] FONT_CANDIDATES = {
            "C:/Windows/Fonts/simhei.ttf",
            "C:/Windows/Fonts/Deng.ttf",
            "C:/Windows/Fonts/Dengb.ttf",
            "C:/Windows/Fonts/STKAITI.TTF",
            "/usr/share/fonts/truetype/arphic/uming.ttc",
            "/System/Library/Fonts/PingFang.ttc",
    };

    private static final DateTimeFormatter FMT = DateTimeFormatter.ofPattern("yyyy-MM-dd HH:mm");

    @Value("${report.pdf.font-path:}")
    private String configuredFontPath;

    // ================================================================ Excel

    public byte[] toExcel(ReportContent c) {
        try (Workbook wb = new XSSFWorkbook(); ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            CellStyle header = headerStyle(wb);
            CellStyle title = titleStyle(wb);
            CellStyle number = numberStyle(wb);

            writeOverviewSheet(wb, c, title, header);
            writeZoneSheet(wb, c, title, header, number);
            writeTrendSheet(wb, c, title, header, number);

            wb.write(out);
            return out.toByteArray();
        } catch (IOException ex) {
            throw new IllegalStateException("生成 Excel 失败: " + ex.getMessage(), ex);
        }
    }

    private void writeOverviewSheet(Workbook wb, ReportContent c, CellStyle title, CellStyle header) {
        Sheet sheet = wb.createSheet("核心指标");
        sheet.setColumnWidth(0, 22 * 256);
        sheet.setColumnWidth(1, 24 * 256);

        ReportContent.Overview o = c.getOverview();
        int r = 0;
        r = putTitle(sheet, r, c.getPeriodStart() + " ~ " + c.getPeriodEnd() + " " + c.getPeriodLabel(), title);

        String[][] rows = {
                {"指标", "数值"},
                {"供水量（立方米）", num(o.getTotalInflow())},
                {"用水量（立方米）", num(o.getWaterUsage())},
                {"泄漏量（立方米）", num(o.getLeakAmount())},
                {"泄漏率（%）", num(o.getLeakRate())},
                {"分区数", str(o.getZoneCount())},
                {"超限分区数", str(o.getOverLimitCount())},
                {"设备总数", str(o.getDeviceTotal())},
                {"设备在线数", str(o.getDeviceOnline())},
                {"设备在线率（%）", num(o.getDeviceOnlineRate())},
                {"报修设备数", str(o.getFaultDeviceCount())},
                {"设备故障率（%）", num(o.getFaultRate())},
                {"工单总数", str(o.getOrderTotal())},
                {"已完成工单", str(o.getOrderCompleted())},
                {"工单完成率（%）", num(o.getOrderCompletionRate())},
                {"平均处理时长（小时）", num(o.getAvgRepairHours())},
                {"夜间疑似漏损分区数", str(o.getNightRiskCount())},
        };
        for (int i = 0; i < rows.length; i++) {
            Row row = sheet.createRow(r++);
            row.createCell(0).setCellValue(rows[i][0]);
            row.createCell(1).setCellValue(rows[i][1]);
            if (i == 0) {
                row.getCell(0).setCellStyle(header);
                row.getCell(1).setCellStyle(header);
            }
        }
        r++;
        r = putTitle(sheet, r, "要点与建议", title);
        for (String line : c.getHighlights()) {
            sheet.createRow(r++).createCell(0).setCellValue("• " + line);
        }
        sheet.createRow(r++).createCell(0)
                .setCellValue("生成时间：" + c.getGeneratedAt().format(FMT));
    }

    private void writeZoneSheet(Workbook wb, ReportContent c, CellStyle title, CellStyle header, CellStyle number) {
        Sheet sheet = wb.createSheet("分区明细");
        String[] cols = {"分区", "供水量", "用水量", "泄漏量", "泄漏率(%)", "超限",
                "夜间最小流量", "疑似漏损", "设备数", "在线数", "报修设备", "故障率(%)", "工单数"};
        int r = putTitle(sheet, 0, "分区明细", title);
        Row head = sheet.createRow(r++);
        for (int i = 0; i < cols.length; i++) {
            head.createCell(i).setCellValue(cols[i]);
            head.getCell(i).setCellStyle(header);
            sheet.setColumnWidth(i, 13 * 256);
        }
        for (ReportContent.ZoneMetric z : c.getZones()) {
            Row row = sheet.createRow(r++);
            int i = 0;
            row.createCell(i++).setCellValue(z.getZoneName());
            putNumber(row, i++, z.getTotalInflow(), number);
            putNumber(row, i++, z.getWaterUsage(), number);
            putNumber(row, i++, z.getLeakAmount(), number);
            putNumber(row, i++, z.getLeakRate(), number);
            row.createCell(i++).setCellValue(Boolean.TRUE.equals(z.getOverLimit()) ? "是" : "否");
            putNumber(row, i++, z.getNightMinFlow(), number);
            row.createCell(i++).setCellValue(Boolean.TRUE.equals(z.getNightRisk()) ? "是" : "否");
            putNumber(row, i++, intToDecimal(z.getDeviceTotal()), number);
            putNumber(row, i++, intToDecimal(z.getDeviceOnline()), number);
            putNumber(row, i++, intToDecimal(z.getFaultDeviceCount()), number);
            putNumber(row, i++, z.getFaultRate(), number);
            putNumber(row, i, intToDecimal(z.getOrderCount()), number);
        }
    }

    private void writeTrendSheet(Workbook wb, ReportContent c, CellStyle title, CellStyle header, CellStyle number) {
        Sheet sheet = wb.createSheet("趋势");
        int r = putTitle(sheet, 0, "逐日趋势", title);
        Row head = sheet.createRow(r++);
        String[] cols = {"日期", "供水量", "用水量", "泄漏率(%)"};
        for (int i = 0; i < cols.length; i++) {
            head.createCell(i).setCellValue(cols[i]);
            head.getCell(i).setCellStyle(header);
            sheet.setColumnWidth(i, 16 * 256);
        }
        ReportContent.Trend t = c.getTrend();
        for (int i = 0; i < t.getLabels().size(); i++) {
            Row row = sheet.createRow(r++);
            row.createCell(0).setCellValue(t.getLabels().get(i));
            row.createCell(1).setCellValue(valueAt(t.getInflow(), i));
            row.createCell(2).setCellValue(valueAt(t.getWaterUsage(), i));
            row.createCell(3).setCellValue(valueAt(t.getLeakRate(), i));
            row.getCell(1).setCellStyle(number);
            row.getCell(2).setCellStyle(number);
            row.getCell(3).setCellStyle(number);
        }
    }

    // ================================================================ PDF

    public byte[] toPdf(ReportContent c) {
        try (PDDocument doc = new PDDocument(); ByteArrayOutputStream out = new ByteArrayOutputStream()) {
            PDType0Font font = loadCjkFont(doc);
            PdfWriter w = new PdfWriter(doc, font);

            w.title(c.getPeriodStart() + " ~ " + c.getPeriodEnd() + "　" + c.getPeriodLabel());
            w.muted("统计区间：" + c.getPeriodStart() + " ~ " + c.getPeriodEnd()
                    + "　｜　生成时间：" + c.getGeneratedAt().format(FMT));

            ReportContent.Overview o = c.getOverview();
            w.section("一、核心指标");
            w.keyValue("供水量", num(o.getTotalInflow()) + " 立方米");
            w.keyValue("用水量", num(o.getWaterUsage()) + " 立方米");
            w.keyValue("泄漏量", num(o.getLeakAmount()) + " 立方米");
            w.keyValue("泄漏率", num(o.getLeakRate()) + " %");
            w.keyValue("超限分区", str(o.getOverLimitCount()) + " / " + str(o.getZoneCount()) + " 个");
            w.keyValue("设备在线率", num(o.getDeviceOnlineRate()) + " %（"
                    + str(o.getDeviceOnline()) + "/" + str(o.getDeviceTotal()) + "）");
            w.keyValue("设备故障率", num(o.getFaultRate()) + " %（报修 "
                    + str(o.getFaultDeviceCount()) + " 台）");
            w.keyValue("抢修工单", str(o.getOrderTotal()) + " 单，完成 "
                    + str(o.getOrderCompleted()) + " 单（" + num(o.getOrderCompletionRate()) + "%）");
            w.keyValue("平均处理时长", o.getAvgRepairHours() == null ? "—"
                    : num(o.getAvgRepairHours()) + " 小时");
            w.keyValue("夜间疑似漏损分区", str(o.getNightRiskCount()) + " 个");

            w.section("二、分区明细");
            w.tableHeader(new String[]{"分区", "供水量", "用水量", "泄漏率", "超限", "疑似漏损"},
                    new float[]{0.26f, 0.17f, 0.17f, 0.14f, 0.11f, 0.15f});
            for (ReportContent.ZoneMetric z : c.getZones()) {
                w.tableRow(new String[]{
                        z.getZoneName(),
                        num(z.getTotalInflow()),
                        num(z.getWaterUsage()),
                        num(z.getLeakRate()) + "%",
                        Boolean.TRUE.equals(z.getOverLimit()) ? "是" : "否",
                        Boolean.TRUE.equals(z.getNightRisk()) ? "是" : "否",
                }, new float[]{0.26f, 0.17f, 0.17f, 0.14f, 0.11f, 0.15f});
            }

            if (c.getComparison() != null) {
                w.section("三、环比");
                w.bullet("对比区间：" + c.getComparison().getPreviousRange());
                w.bullet("泄漏率变化：" + signed(c.getComparison().getLeakRateDelta()) + " 个百分点");
                w.bullet("供水量变化：" + signed(c.getComparison().getInflowDeltaRate()) + " %");
                w.bullet("用水量变化：" + signed(c.getComparison().getWaterUsageDeltaRate()) + " %");
            }

            if (!c.getHighlights().isEmpty()) {
                w.section("四、要点与建议");
                for (String line : c.getHighlights()) {
                    w.bullet(line);
                }
            }

            w.close();
            doc.save(out);
            return out.toByteArray();
        } catch (IOException ex) {
            throw new IllegalStateException("生成 PDF 失败: " + ex.getMessage(), ex);
        }
    }

    private PDType0Font loadCjkFont(PDDocument doc) throws IOException {
        List<String> candidates = new ArrayList<>();
        if (configuredFontPath != null && !configuredFontPath.isBlank()) {
            candidates.add(configuredFontPath);
        }
        candidates.addAll(List.of(FONT_CANDIDATES));

        for (String path : candidates) {
            File file = new File(path);
            if (!file.isFile()) {
                continue;
            }
            try {
                PDType0Font font = PDType0Font.load(doc, file);
                log.info("报表 PDF 使用中文字体: {}", path);
                return font;
            } catch (Exception ex) {
                log.warn("字体 {} 加载失败，尝试下一个: {}", path, ex.getMessage());
            }
        }
        throw new BusinessException(ErrorCode.REPORT_PDF_FONT_MISSING,
                "找不到可用的中文字体，PDF 导出会变成方块。请把 TTF 字体放到 "
                        + FONT_CANDIDATES[0] + "，或配置 report.pdf.font-path 指定字体路径。");
    }

    /**
     * 极简 PDF 排版器：按行往下写，自动换行与分页。
     * 报表是纯文字 + 简单表格，用不上复杂的排版引擎。
     */
    private static final class PdfWriter {
        private static final float MARGIN = 45f;
        private static final float LEADING = 17f;

        private final PDDocument doc;
        private final PDType0Font font;
        private PDPage page;
        private PDPageContentStream cs;
        private float y;
        private float width;

        PdfWriter(PDDocument doc, PDType0Font font) throws IOException {
            this.doc = doc;
            this.font = font;
            newPage();
        }

        private void newPage() throws IOException {
            if (cs != null) {
                cs.close();
            }
            page = new PDPage(PDRectangle.A4);
            doc.addPage(page);
            cs = new PDPageContentStream(doc, page);
            width = page.getMediaBox().getWidth() - MARGIN * 2;
            y = page.getMediaBox().getHeight() - MARGIN;
        }

        private void ensure(float needed) throws IOException {
            if (y - needed < MARGIN) {
                newPage();
            }
        }

        void title(String text) throws IOException {
            write(text, 17f, 0f);
            y -= 4;
        }

        void muted(String text) throws IOException {
            write(text, 9f, 0f);
            y -= 6;
        }

        void section(String text) throws IOException {
            y -= 6;
            ensure(LEADING * 2);
            write(text, 13f, 0f);
            y -= 2;
        }

        void keyValue(String key, String value) throws IOException {
            write("· " + key + "：" + value, 10.5f, 0f);
        }

        void bullet(String text) throws IOException {
            for (String line : wrap("· " + text, 10.5f)) {
                write(line, 10.5f, 0f);
            }
        }

        void tableHeader(String[] cells, float[] ratios) throws IOException {
            tableRow(cells, ratios);
        }

        void tableRow(String[] cells, float[] ratios) throws IOException {
            ensure(LEADING);
            float x = MARGIN;
            for (int i = 0; i < cells.length; i++) {
                String cell = sanitize(cells[i]);
                // 超宽就截断，避免串列
                while (textWidth(cell, 10f) > width * ratios[i] - 6 && cell.length() > 1) {
                    cell = cell.substring(0, cell.length() - 1);
                }
                cs.beginText();
                cs.setFont(font, 10f);
                cs.newLineAtOffset(x, y);
                cs.showText(cell);
                cs.endText();
                x += width * ratios[i];
            }
            y -= LEADING;
        }

        void write(String text, float size, float indent) throws IOException {
            for (String line : wrap(text, size)) {
                ensure(LEADING);
                cs.beginText();
                cs.setFont(font, size);
                cs.newLineAtOffset(MARGIN + indent, y);
                cs.showText(line);
                cs.endText();
                y -= LEADING;
            }
        }

        private List<String> wrap(String text, float size) throws IOException {
            // 必须在这里收敛字符：wrap 内部会调 getStringWidth，
            // 字体缺字形时就是这一步抛异常。放在调用方容易漏（bullet 就直接调的 wrap）。
            text = sanitize(text);
            List<String> lines = new ArrayList<>();
            StringBuilder line = new StringBuilder();
            for (int i = 0; i < text.length(); i++) {
                char ch = text.charAt(i);
                if (ch == '\n') {
                    lines.add(line.toString());
                    line.setLength(0);
                    continue;
                }
                line.append(ch);
                if (textWidth(line.toString(), size) > width) {
                    line.deleteCharAt(line.length() - 1);
                    lines.add(line.toString());
                    line.setLength(0);
                    line.append(ch);
                }
            }
            if (line.length() > 0) {
                lines.add(line.toString());
            }
            if (lines.isEmpty()) {
                lines.add("");
            }
            return lines;
        }

        private float textWidth(String text, float size) throws IOException {
            return font.getStringWidth(text) / 1000f * size;
        }

        void close() throws IOException {
            if (cs != null) {
                cs.close();
                cs = null;
            }
        }
    }

    // ================================================================ 工具

    /**
     * 把文本收敛到中文字体一定覆盖的字符集。
     *
     * <p>起因：单位写成 {@code m³} 时 PDFBox 直接抛
     * 「No glyph for U+00B3 (³) in font SimHei」，整份报表导出 500。
     * 中文字体对西文符号的覆盖并不完整（上标、下标、数学符号经常缺），
     * 所以这里做一层「常见符号替换 + 字符区间白名单」，
     * 避免任何一个生僻字符炸掉整份报表。</p>
     */
    private static final java.util.Map<Character, String> CHAR_REPLACEMENTS = java.util.Map.ofEntries(
            java.util.Map.entry('³', "3"), java.util.Map.entry('²', "2"), java.util.Map.entry('¹', "1"),
            java.util.Map.entry('±', "±"), java.util.Map.entry('≤', "<="), java.util.Map.entry('≥', ">="),
            java.util.Map.entry('→', "->"), java.util.Map.entry('×', "x"), java.util.Map.entry('÷', "/"),
            java.util.Map.entry('℃', "℃"), java.util.Map.entry('\u00A0', " "));

    static String sanitize(String text) {
        if (text == null) {
            return "";
        }
        StringBuilder sb = new StringBuilder(text.length());
        for (int i = 0; i < text.length(); i++) {
            char ch = text.charAt(i);
            String replacement = CHAR_REPLACEMENTS.get(ch);
            if (replacement != null) {
                sb.append(replacement);
            } else if (isFontSafe(ch)) {
                sb.append(ch);
            } else {
                sb.append(' ');
            }
        }
        return sb.toString();
    }

    /** SimHei 一类中文字体稳定覆盖的字符区间 */
    private static boolean isFontSafe(char ch) {
        if (ch >= 0x20 && ch <= 0x7E) {
            return true;    // ASCII 可打印
        }
        if (ch >= 0x4E00 && ch <= 0x9FFF) {
            return true;    // CJK 统一表意文字
        }
        if (ch >= 0x3000 && ch <= 0x303F) {
            return true;    // CJK 标点（、。「」等）
        }
        if (ch >= 0xFF00 && ch <= 0xFFEF) {
            return true;    // 全角字符（：｜　等）
        }
        return ch == '·' || ch == '—' || ch == '～';
    }

    private int putTitle(Sheet sheet, int rowIndex, String text, CellStyle style) {
        Row row = sheet.createRow(rowIndex);
        row.createCell(0).setCellValue(text);
        row.getCell(0).setCellStyle(style);
        return rowIndex + 2;
    }

    /**
     * 写数值单元格：null 写成空白单元格。
     * 不用三元表达式是因为 POI 的 setCellValue 重载在 String/double 混用时会解析失败。
     */
    private void putNumber(Row row, int idx, BigDecimal value, CellStyle style) {
        org.apache.poi.ss.usermodel.Cell cell = row.createCell(idx);
        if (value == null) {
            cell.setBlank();
        } else {
            cell.setCellValue(value.doubleValue());
        }
        if (style != null) {
            cell.setCellStyle(style);
        }
    }

    private BigDecimal intToDecimal(Integer v) {
        return v == null ? null : BigDecimal.valueOf(v);
    }

    private CellStyle titleStyle(Workbook wb) {
        Font f = wb.createFont();
        f.setBold(true);
        f.setFontHeightInPoints((short) 13);
        CellStyle s = wb.createCellStyle();
        s.setFont(f);
        return s;
    }

    private CellStyle headerStyle(Workbook wb) {
        Font f = wb.createFont();
        f.setBold(true);
        CellStyle s = wb.createCellStyle();
        s.setFont(f);
        s.setFillForegroundColor(IndexedColors.GREY_25_PERCENT.getIndex());
        s.setFillPattern(FillPatternType.SOLID_FOREGROUND);
        s.setBorderBottom(BorderStyle.THIN);
        s.setAlignment(HorizontalAlignment.CENTER);
        return s;
    }

    private CellStyle numberStyle(Workbook wb) {
        CellStyle s = wb.createCellStyle();
        s.setDataFormat(wb.createDataFormat().getFormat("#,##0.00"));
        return s;
    }

    private double valueAt(List<BigDecimal> list, int index) {
        if (index >= list.size() || list.get(index) == null) {
            return 0d;
        }
        return list.get(index).doubleValue();
    }

    private String num(BigDecimal v) {
        return v == null ? "—" : v.setScale(2, RoundingMode.HALF_UP).toPlainString();
    }

    private String str(Integer v) {
        return v == null ? "0" : String.valueOf(v);
    }

    private String signed(BigDecimal v) {
        if (v == null) {
            return "—";
        }
        return (v.signum() > 0 ? "+" : "") + v.setScale(2, RoundingMode.HALF_UP).toPlainString();
    }
}
