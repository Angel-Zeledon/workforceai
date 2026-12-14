/* eslint-disable @typescript-eslint/no-explicit-any */
/**
 * The Office.js side of each host: read what the person selected, write what the agent answered. Office.js is loaded by the task pane from
 * Microsoft (appsforoffice.microsoft.com); there are no types for it here, so the globals are `any`.
 *
 * What this file never does: send anything. There is no send call of any kind in it (a test reads this file to keep it so): an Outlook draft is
 * written into the compose window (setSelectedDataAsync) or shown in a reply form the person sends themselves (displayReplyForm).
 */
import { pickLayout, rangeToCsv, uniqueSheetName, type SheetPlan, type SlidePlan } from "./core";

declare const Office: any;
declare const Word: any;
declare const Excel: any;
declare const PowerPoint: any;

const failed = () => new Error("office-write");

// ---------------------------------------------------------------- Word

export const word = {
  /** The selected text ("" when nothing is selected). */
  async selection(): Promise<string> {
    return Word.run(async (ctx: any) => { const r = ctx.document.getSelection(); r.load("text"); await ctx.sync(); return String(r.text ?? ""); });
  },
  /** The text of the whole document (for "ask about this document" when nothing is selected). */
  async body(): Promise<string> {
    return Word.run(async (ctx: any) => { const b = ctx.document.body; b.load("text"); await ctx.sync(); return String(b.text ?? ""); });
  },
  /** Replaces the selection WITH TRACKED CHANGES: the author reviews and accepts or rejects it like a colleague's edit. */
  async replaceTracked(text: string): Promise<void> {
    try {
      await Word.run(async (ctx: any) => {
        const doc = ctx.document;
        doc.load("changeTrackingMode"); await ctx.sync();
        const before = doc.changeTrackingMode;
        doc.changeTrackingMode = Word.ChangeTrackingMode.trackAll; await ctx.sync();
        try { ctx.document.getSelection().insertText(text, Word.InsertLocation.replace); await ctx.sync(); }
        finally { doc.changeTrackingMode = before; await ctx.sync(); }
      });
    } catch { throw failed(); }
  },
  /** Inserts text after the selection (a deliverable, a summary, the sources) as new paragraphs; the document's own styles apply. */
  async insert(text: string): Promise<void> {
    try {
      await Word.run(async (ctx: any) => {
        const sel = ctx.document.getSelection();
        const paras = text.split(/\n{2,}/).filter((p) => p.trim());
        let at = sel;
        for (const p of paras) at = at.insertParagraph(p.trim(), Word.InsertLocation.after);
        await ctx.sync();
      });
    } catch { throw failed(); }
  },
};

// ---------------------------------------------------------------- Excel

export const excel = {
  /** The selected range as CSV; with a single cell selected, the used range of the sheet. */
  async data(): Promise<{ csv: string; truncated: boolean; address: string }> {
    return Excel.run(async (ctx: any) => {
      let r = ctx.workbook.getSelectedRange();
      r.load("address,rowCount,columnCount"); await ctx.sync();
      if (r.rowCount * r.columnCount === 1) { r = ctx.workbook.worksheets.getActiveWorksheet().getUsedRange(true); r.load("address"); }
      r.load("formulas"); await ctx.sync();
      const { csv, truncated } = rangeToCsv(r.formulas as unknown[][]);
      return { csv, truncated, address: String(r.address ?? "") };
    });
  },
  /** Writes the plan (values and formulas) into a NEW sheet and leaves the person's own sheets untouched. */
  async writeNewSheet(plan: SheetPlan): Promise<string> {
    try {
      return await Excel.run(async (ctx: any) => {
        const sheets = ctx.workbook.worksheets; sheets.load("items/name"); await ctx.sync();
        const name = uniqueSheetName(plan.name, sheets.items.map((s: any) => String(s.name)));
        const sheet = sheets.add(name);
        const rng = sheet.getRangeByIndexes(0, 0, plan.rows, plan.cols);
        rng.formulas = plan.values; // "=..." cells become live formulas; the server already turned the unsafe ones into text
        sheet.getRangeByIndexes(0, 0, 1, plan.cols).format.font.bold = true;
        sheet.getUsedRange().format.autofitColumns();
        sheet.activate(); await ctx.sync();
        return name;
      });
    } catch { throw failed(); }
  },
};

// ---------------------------------------------------------------- PowerPoint

export const powerpoint = {
  /** The selected text of the slide (the base of "slides from this"), "" when there is none. */
  selection(): Promise<string> {
    return new Promise((res) => Office.context.document.getSelectedDataAsync(Office.CoercionType.Text, (r: any) => res(r.status === Office.AsyncResultStatus.Succeeded ? String(r.value ?? "") : "")));
  },
  /**
   * Adds the slides to the OPEN presentation with ITS layouts, so a presentation started from the company template keeps the company's look.
   * The title and the bullets go into the placeholders of the layout; when it has none, into text boxes.
   */
  async addSlides(slides: SlidePlan[]): Promise<number> {
    try {
      return await PowerPoint.run(async (ctx: any) => {
        const masters = ctx.presentation.slideMasters; masters.load("items/id"); await ctx.sync();
        const master = masters.items[0];
        const layouts = master.layouts; layouts.load("items/id,items/name"); await ctx.sync();
        const layoutId = pickLayout(layouts.items.map((l: any) => ({ id: String(l.id), name: String(l.name) })));
        let n = 0;
        for (const s of slides) {
          ctx.presentation.slides.add(layoutId ? { slideMasterId: master.id, layoutId } : { slideMasterId: master.id });
          await ctx.sync();
          const all = ctx.presentation.slides; all.load("items"); await ctx.sync();
          const slide = all.items[all.items.length - 1];
          const shapes = slide.shapes; shapes.load("items/name,items/type"); await ctx.sync();
          const boxes = shapes.items;
          if (boxes.length >= 2) { boxes[0].textFrame.textRange.text = s.title; boxes[1].textFrame.textRange.text = s.body; }
          else {
            const t = shapes.addTextBox(s.title, { left: 48, top: 30, width: 624, height: 60 }); t.textFrame.textRange.font.bold = true; t.textFrame.textRange.font.size = 28;
            shapes.addTextBox(s.body, { left: 48, top: 110, width: 624, height: 360 });
          }
          await ctx.sync();
          n++;
        }
        return n;
      });
    } catch { throw failed(); }
  },
};

// ---------------------------------------------------------------- Outlook

const cb = <T>(fn: (done: (r: any) => void) => void): Promise<T> => new Promise((res, rej) => fn((r: any) => (r.status === Office.AsyncResultStatus.Succeeded ? res(r.value as T) : rej(failed()))));

export const outlook = {
  /** Compose window (a reply or a new message being written) or reading pane. */
  isCompose(): boolean { const it = Office.context.mailbox.item; return !!it && typeof it.body?.setSelectedDataAsync === "function" && typeof it.subject?.setAsync === "function"; },
  /** Subject, sender and body of the message that is open, as one text for the agent. */
  async thread(): Promise<string> {
    const it = Office.context.mailbox.item;
    if (!it) return "";
    const body = await cb<string>((d) => it.body.getAsync(Office.CoercionType.Text, d));
    const subject = typeof it.subject === "string" ? it.subject : await cb<string>((d) => it.subject.getAsync(d)).catch(() => "");
    const from = it.from?.emailAddress ? `${it.from.displayName ?? ""} <${it.from.emailAddress}>` : "";
    return [subject && `Asunto: ${subject}`, from && `De: ${from}`, "", body].filter((x) => x !== undefined && x !== false).join("\n");
  },
  /** Writes the draft where the cursor is, in the message being written. It is NOT sent: sending is the person's own button. */
  async intoDraft(text: string): Promise<void> {
    const it = Office.context.mailbox.item;
    await cb<void>((d) => it.body.setSelectedDataAsync(text, { coercionType: Office.CoercionType.Text }, d));
  },
  /** Opens a reply window with the draft as its text (reading pane). Opening is all that happens: the person reviews it and sends it. */
  openReply(text: string): void { Office.context.mailbox.item.displayReplyForm(text); },
  /** Attaches a file of the company to the message being written. */
  async attach(name: string, base64: string): Promise<void> {
    const it = Office.context.mailbox.item;
    await cb<string>((d) => it.addFileAttachmentFromBase64Async(base64, name, { isInline: false }, d));
  },
};
