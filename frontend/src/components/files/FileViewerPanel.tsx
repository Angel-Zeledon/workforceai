"use client";
import { useCallback, useEffect, useMemo, useRef, useState, type FormEvent } from "react";
import { useT } from "@/lib/i18n";
import { drive, DriveError, type DiffResult, type DriveFile, type DriveVersion, type Preview } from "@/lib/drive";
import { EDITABLE, PREVIEWED, TEXTUAL, fileKind, fmtBytes, useFileViewer } from "@/lib/fileView";
import { useStore } from "@/lib/store";
import { useDriveNav } from "@/lib/drive";
import { Icon } from "../icons";
import { useAgentName } from "../ui";
import { FileBadge } from "./FileCard";
import { AskForChange } from "./AskForChange";
import { CommentsPanel, SelectionBar, useCommentHighlights, useFileComments, useSelectionQuote } from "./AnchoredComments";
import { ANCHORABLE } from "@/lib/anchoredComments";
import { Markdown } from "./markdown";
import { parseCsv } from "@/lib/csv";
import { DeckView } from "./DeckView";
import { ChangesPanel } from "./ChangesPanel";
import { CodeView, DiffView, DocView, ImageView, JsonView, PdfBytesView, SheetView, TableView } from "./viewers";
import { DetailPanel, dropDetailUrl, useDetailUrl } from "../ui/DetailPanel";
import { errorText } from "@/lib/errors";

const FILE_PARAM = "archivo";

type Load = { state: "loading" } | { state: "error"; code: string } | { state: "ok"; file: DriveFile; versions: DriveVersion[] };

/** Right side panel, like Claude artifacts / ChatGPT canvas: the file chosen in the chat, by type, with versions, edit and "ask for changes".
 *  The frame is the single side panel (components/ui/DetailPanel.tsx), one layer above the others; ?archivo=<path> says
 *  which file is open, so Back closes it. Wider than the pedido (560 px): tables and documents need the room. */
export function FileViewerPanel() {
  const ref = useFileViewer((s) => s.ref);
  const close = useFileViewer((s) => s.close);
  const { t } = useT();
  const name = useAgentName();
  const [load, setLoad] = useState<Load>({ state: "loading" });
  const [version, setVersion] = useState(0); // 0 = latest
  const [showDiff, setShowDiff] = useState(false);
  const [editing, setEditing] = useState(false);
  // the agent that touched this path last (file.activity) refreshes the panel
  const touched = useStore((s) => (ref ? Object.values(s.files).find((f) => f.path === ref.path)?.ts : 0));
  const rev = useFileViewer((s) => s.rev); // an Undo in a chat card changed this file
  // F7: comments anchored to a passage (text documents only)
  const [commentsOpen, setCommentsOpen] = useState(false);
  const [activeThread, setActiveThread] = useState<string | null>(null);
  const bodyRef = useRef<HTMLDivElement>(null);
  const composerRef = useRef<HTMLTextAreaElement>(null);

  const reload = useCallback(async () => {
    if (!ref) return;
    try {
      const file = ref.file_id ? await drive.file(ref.file_id) : await drive.byPath(ref.path);
      if (!file) { setLoad({ state: "error", code: "not_found" }); return; }
      const versions = await drive.versions(file.id).catch(() => [] as DriveVersion[]);
      setLoad({ state: "ok", file, versions });
    } catch (e) {
      setLoad({ state: "error", code: e instanceof DriveError ? e.code : "unavailable" });
    }
  }, [ref]);
  // B6: a figure's source opens at the exact version the task read; anything else opens the latest
  useEffect(() => { setLoad({ state: "loading" }); setVersion(ref?.action === "evidence" && ref.version ? ref.version : 0); setShowDiff(false); setEditing(false); reload(); }, [ref?.path, ref?.file_id, reload]); // eslint-disable-line react-hooks/exhaustive-deps
  useEffect(() => { if (touched) reload(); }, [touched, reload]);
  useEffect(() => { if (rev) reload(); }, [rev, reload]);
  const open = useFileViewer((s) => s.open);
  useDetailUrl(FILE_PARAM, ref?.path, (path) => {
    if (!path) close();
    else if (useFileViewer.getState().ref?.path !== path) open({ path, name: path.split("/").pop() || path });
  });

  const file = load.state === "ok" ? load.file : null;
  const kind = fileKind(file?.name ?? ref?.name ?? "", file?.mime ?? ref?.mime);
  const current = file?.current_version ?? 0;
  const shown = version || current;
  const author = file?.updated_by;
  const anchorable = !!file && ANCHORABLE.includes(kind) && !editing && !showDiff;
  const fc = useFileComments(file, shown, !!file && ANCHORABLE.includes(kind));
  const sel = useSelectionQuote(bodyRef, anchorable);
  const reveal = useCommentHighlights(bodyRef, fc.threads, activeThread, anchorable && commentsOpen);
  useEffect(() => { setCommentsOpen(false); setActiveThread(null); }, [ref?.path]);
  const startComment = () => { setCommentsOpen(true); window.setTimeout(() => composerRef.current?.focus(), 0); };

  if (!ref) return null;

  return (
    <DetailPanel
      testId="file-viewer" label={t("detail.kind.file")} concept="file" layout="fill" width="lg" layer={2}
      ariaLabel={t("fileviewer.panelLabel", { name: ref.name })} title={file?.name ?? ref.name} titleTestId="viewer-title"
      closeLabel={t("fileviewer.close")} closeTestId="viewer-close" backTestId="viewer-back" onClose={close} canEscape={() => !editing}
      data={{ "data-kind": kind, "data-version": shown }} leading={<FileBadge kind={kind} />}
      subtitle={<>
        <span className="block truncate">
          {t(`fileviewer.kind.${kind}`)}{file ? ` · ${fmtBytes(file.size)}` : ""}
          {author ? ` · ${author.kind === "agent" ? name(author.id) : author.kind === "human" ? t("drive.person") : t("drive.system")}` : ""}
        </span>
        <span className="block truncate font-mono text-[10px]">{ref.path}</span>
      </>}
    >

      {file && (
        <Toolbar
          file={file} kind={kind} version={version} shown={shown} showDiff={showDiff} editing={editing}
          onVersion={(v) => { setVersion(v === current ? 0 : v); setShowDiff(false); }}
          onDiff={() => setShowDiff((d) => !d)} onEdit={() => { setVersion(0); setShowDiff(false); setEditing(true); }}
          comments={anchorable ? { open: commentsOpen, count: fc.open, onToggle: () => setCommentsOpen((o) => !o) } : undefined}
        />
      )}

      <div className="flex min-h-0 flex-1 flex-col sm:flex-row">
      <div ref={bodyRef} className="min-h-0 flex-1 overflow-auto" data-testid="viewer-body">
        {anchorable && <SelectionBar quote={sel.quote} onComment={startComment} onDismiss={sel.clear} />}
        {load.state === "loading" && <div className="p-6 text-center text-xs text-mute">{t("drive.loading")}</div>}
        {load.state === "error" && <div role="alert" data-testid="viewer-error" className="p-6 text-center text-xs text-err">{load.code === "not_found" || load.code === "404" ? t("fileviewer.gone") : errorText({ code: load.code })}</div>}
        {file && (editing
          ? <Editor key={file.id} file={file} kind={kind} onDone={async (saved) => { setEditing(false); if (saved) await reload(); }} />
          : <Body file={file} kind={kind} version={shown} latest={current} showDiff={showDiff} />)}
      </div>
      {file && anchorable && commentsOpen && (
        <CommentsPanel file={file} versions={load.state === "ok" ? load.versions : []} shown={shown} state={fc} pending={sel.quote} onClearPending={sel.clear}
          onVersion={(v) => { setVersion(v === current ? 0 : v); setShowDiff(false); }} active={activeThread} onActive={setActiveThread} onReveal={reveal} composerRef={composerRef} />
      )}
      </div>

      {file && <AskForChange file={file} versions={load.state === "ok" ? load.versions : []} />}
    </DetailPanel>
  );
}

function Toolbar({ file, kind, version, shown, showDiff, editing, onVersion, onDiff, onEdit, comments }: {
  file: DriveFile; kind: ReturnType<typeof fileKind>; version: number; shown: number; showDiff: boolean; editing: boolean;
  onVersion: (v: number) => void; onDiff: () => void; onEdit: () => void;
  comments?: { open: boolean; count: number; onToggle: () => void };
}) {
  const { t } = useT();
  const show = useDriveNav((s) => s.show);
  const close = useFileViewer((s) => s.close);
  const editInChat = useFileViewer((s) => s.editInChat);
  const setEditInChat = useFileViewer((s) => s.setEditInChat);
  const textual = TEXTUAL.includes(kind);
  const nums = useMemo(() => Array.from({ length: file.current_version }, (_, i) => file.current_version - i), [file.current_version]);
  // phones: version and Edit stay in view, the rest folds under "More" (same buttons, so ids stay unique); from sm up, one row
  const [more, setMore] = useState(false);
  const canDiff = textual && shown > 1 && !editing;
  const canChat = kind !== "pdf" && kind !== "image" && kind !== "other";
  const folded = (canDiff ? 1 : 0) + (canChat ? 1 : 0) + 2;
  const btn = "min-h-10 rounded-md border px-2 py-1 font-medium sm:min-h-0";
  return (
    <div className="flex flex-wrap items-center gap-1.5 border-b border-line px-3 py-2 text-[11.5px]">
      <label className="flex items-center gap-1 text-mute">
        <span className="sr-only">{t("fileviewer.version")}</span>
        <select data-testid="viewer-version" value={shown} disabled={editing} onChange={(e) => onVersion(Number(e.target.value))}
          className="rounded-md border border-line bg-panel2 px-1.5 py-1 font-mono text-ink outline-none focus:border-accent">
          {nums.map((n) => <option key={n} value={n}>v{n}{n === file.current_version ? ` · ${t("fileviewer.latest")}` : ""}</option>)}
        </select>
      </label>
      {EDITABLE.includes(kind) && !editing && version === 0 && (
        <button type="button" data-testid="viewer-edit" onClick={onEdit} className={`inline-flex items-center gap-1 border-line text-ink2 hover:border-accent ${btn}`}>
          <Icon name="edit" size={12} />{t("fileviewer.edit")}
        </button>
      )}
      {comments && (
        <button type="button" data-testid="viewer-comments-toggle" aria-pressed={comments.open} onClick={comments.onToggle}
          className={`inline-flex items-center gap-1 ${btn} ${comments.open ? "border-accent bg-accent/10 text-accent-hover" : "border-line text-ink2 hover:border-accent"}`}>
          <Icon name="chat" size={12} />{t("fcomments.title")}{comments.count > 0 && <span className="rounded-full bg-accent/10 px-1.5 font-mono text-[10.5px]">{comments.count}</span>}
        </button>
      )}
      <span className="flex-1" />
      <button type="button" data-testid="viewer-more" aria-expanded={more} onClick={() => setMore((m) => !m)}
        className="inline-flex min-h-10 items-center gap-1 rounded-md border border-dashed border-line-strong px-2.5 font-semibold text-ink2 sm:hidden">
        {more ? t("fileviewer.lessActions") : t("fileviewer.moreActions")} <span className="font-mono text-mute">{folded}</span>
        <Icon name="down" size={12} className={`transition-transform ${more ? "rotate-180" : ""}`} />
      </button>
      <span className={`${more ? "flex w-full flex-wrap items-center gap-1.5" : "hidden"} sm:contents`}>
      {canDiff && (
        <button type="button" data-testid="viewer-diff-toggle" aria-pressed={showDiff} onClick={onDiff}
          className={`${btn} ${showDiff ? "border-accent bg-accent/10 text-accent-hover" : "border-line text-ink2 hover:border-accent"}`}>
          {t("fileviewer.changes")}
        </button>
      )}
      {canChat && (
        <button type="button" data-testid="viewer-edit-in-chat" aria-pressed={editInChat} title={t("fileviewer.editInChatTitle")} onClick={() => setEditInChat(!editInChat)}
          className={`${btn} ${editInChat ? "border-accent bg-accent/10 text-accent-hover" : "border-line text-ink2 hover:border-accent"}`}>
          {editInChat ? t("fileviewer.editInChatOn") : t("fileviewer.editInChat")}
        </button>
      )}
      <button type="button" data-testid="viewer-download" onClick={() => drive.download(file).catch(() => {})} className={`border-line text-ink2 hover:border-accent ${btn}`}>{t("fileviewer.download")}</button>
      <button type="button" data-testid="viewer-open-files" onClick={() => { dropDetailUrl(FILE_PARAM); close(); show(file.path.split("/").slice(0, -1).join("/") || "/"); }}
        className={`border-line text-ink2 hover:border-accent ${btn}`}>{t("fileviewer.openInFiles")}</button>
      </span>
      {version > 0 && version !== file.current_version && (
        <span className="w-full text-[11px] text-warn">{t("fileviewer.oldVersion", { v: version })}</span>
      )}
    </div>
  );
}

/** The content by type. Text comes from /text (what an agent would read); PDF and images from /content. */
function Body({ file, kind, version, latest, showDiff }: { file: DriveFile; kind: ReturnType<typeof fileKind>; version: number; latest: number; showDiff: boolean }) {
  const { t } = useT();
  const [text, setText] = useState<{ text: string; more: boolean } | null>(null);
  const [blob, setBlob] = useState<Blob | null>(null);
  const [preview, setPreview] = useState<Preview | null>(null);
  const [diff, setDiff] = useState<DiffResult | null>(null);
  const [err, setErr] = useState("");
  const [reload, setReload] = useState(0);
  const binary = kind === "pdf" || kind === "image";
  useEffect(() => {
    let dead = false;
    setText(null); setBlob(null); setPreview(null); setErr("");
    const v = version === latest ? 0 : version;
    if (PREVIEWED.includes(kind)) drive.preview(file.id, v).then((p) => !dead && setPreview(p)).catch(() => !dead && setErr("load"));
    else if (TEXTUAL.includes(kind)) drive.text(file.id, v).then((r) => !dead && setText({ text: r.text, more: r.more })).catch(() => !dead && setErr("load"));
    else if (binary) drive.blob(file.id, v).then((b) => !dead && setBlob(b)).catch(() => !dead && setErr("load"));
    return () => { dead = true; };
  }, [file.id, file.current_version, version, latest, kind, binary, reload]);
  useEffect(() => {
    setDiff(null);
    if (!showDiff || version < 2) return;
    let dead = false;
    drive.diff(file.id, version - 1, version).then((d) => !dead && setDiff(d)).catch(() => !dead && setErr("load"));
    return () => { dead = true; };
  }, [showDiff, file.id, version, file.current_version]);

  if (err) return <div role="alert" className="p-6 text-center text-xs text-err">{errorText({ code: err })}</div>;
  if (showDiff) return <div className="p-3">{diff ? <DiffView lines={diff.lines} added={diff.added} removed={diff.removed} /> : <div className="text-xs text-mute">{t("drive.loading")}</div>}</div>;
  if (kind === "other") {
    return (
      <div data-testid="viewer-nopreview" className="flex h-full flex-col items-center justify-center gap-3 p-8 text-center">
        <FileBadge kind="other" size={52} />
        <p className="max-w-[300px] text-xs leading-relaxed text-mute">{t("fileviewer.noPreview")}</p>
        <button type="button" onClick={() => drive.download(file).catch(() => {})} className="rounded-md border border-accent bg-accent px-3 py-1.5 text-xs font-semibold text-white hover:bg-accent-hover">{t("fileviewer.download")}</button>
      </div>
    );
  }
  if (PREVIEWED.includes(kind)) {
    if (!preview) return <div className="p-6 text-center text-xs text-mute">{t("drive.loading")}</div>;
    if (preview.kind === "none") {
      return (
        <div data-testid="viewer-nopreview" className="flex h-full flex-col items-center justify-center gap-3 p-8 text-center">
          <FileBadge kind={kind} size={52} />
          <p className="max-w-[300px] text-xs leading-relaxed text-mute">{t("fileviewer.noPreview")}</p>
          <button type="button" onClick={() => drive.download(file).catch(() => {})} className="rounded-md border border-accent bg-accent px-3 py-1.5 text-xs font-semibold text-white hover:bg-accent-hover">{t("fileviewer.download")}</button>
        </div>
      );
    }
    return (
      <div className="p-3">
        {preview.truncated && <div className="mb-2 rounded-md bg-warn/10 px-2 py-1 text-[11px] text-warn">{t("fileviewer.truncated")}</div>}
        {preview.kind === "sheets" ? <SheetView key={file.id} sheets={preview.sheets ?? []} />
          : preview.kind === "slides" ? <DeckView slides={preview.slides ?? []} />
          : <DocView blocks={preview.blocks ?? []} />}
        {kind === "doc" && version === latest && <div className="-mx-3 -mb-3 mt-3"><ChangesPanel fileId={file.id} version={0} onChanged={() => setReload((n) => n + 1)} /></div>}
      </div>
    );
  }
  if (binary) {
    if (!blob) return <div className="p-6 text-center text-xs text-mute">{t("drive.loading")}</div>;
    return kind === "pdf" ? <PdfBytesView blob={blob} /> : <ImageView blob={blob} name={file.name} />;
  }
  if (!text) return <div className="p-6 text-center text-xs text-mute">{t("drive.loading")}</div>;
  return (
    <div className="p-3">
      {text.more && <div className="mb-2 rounded-md bg-warn/10 px-2 py-1 text-[11px] text-warn">{t("fileviewer.truncated")}</div>}
      {kind === "markdown" ? <Markdown text={text.text} />
        : kind === "csv" ? <TableView rows={parseCsv(text.text)} />
        : kind === "json" ? <JsonView text={text.text} />
        : <CodeView text={text.text} />}
    </div>
  );
}

/** Direct editing of text files: saves a new version with expected_version; a 409 offers to reload or overwrite. */
function Editor({ file, kind, onDone }: { file: DriveFile; kind: string; onDone: (saved: boolean) => void }) {
  const { t } = useT();
  const [text, setText] = useState<string | null>(null);
  const [more, setMore] = useState(false);
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const [conflict, setConflict] = useState<number | null>(null);
  const area = useRef<HTMLTextAreaElement>(null);
  useEffect(() => {
    drive.text(file.id, 0).then((r) => { setText(r.text); setMore(r.more); }).catch(() => setErr("load"));
  }, [file.id]);
  useEffect(() => { if (text !== null) area.current?.focus(); }, [text === null]); // eslint-disable-line react-hooks/exhaustive-deps

  const save = async (expected: number) => {
    if (text === null) return;
    setBusy(true); setErr(""); setConflict(null);
    try {
      await drive.save(file.id, text, expected, t("fileviewer.editMessage"));
      onDone(true);
    } catch (e) {
      if (e instanceof DriveError && e.code === "version_conflict") setConflict(e.currentVersion ?? file.current_version);
      else setErr(e instanceof DriveError ? e.code : "unavailable");
    }
    setBusy(false);
  };
  const submit = (e: FormEvent) => { e.preventDefault(); save(file.current_version); };
  if (more) return <div className="p-4 text-xs text-warn" role="alert">{t("fileviewer.tooBigToEdit")}<div className="mt-2"><button type="button" className="rounded-md border border-line px-2 py-1" onClick={() => onDone(false)}>{t("fileviewer.cancel")}</button></div></div>;
  return (
    <form onSubmit={submit} data-testid="viewer-editor" className="flex h-full min-h-[280px] flex-col gap-2 p-3">
      {conflict !== null && (
        <div role="alert" data-testid="viewer-conflict" className="rounded-lg border border-warn/40 bg-warn/10 p-2.5 text-[11.5px] text-ink">
          <p className="font-semibold">{t("fileviewer.conflictTitle")}</p>
          <p className="mt-0.5 text-ink2">{t("fileviewer.conflictBody", { v: conflict })}</p>
          <div className="mt-2 flex gap-2">
            <button type="button" data-testid="viewer-conflict-overwrite" onClick={() => save(conflict)} className="rounded-md border border-warn px-2 py-1 font-semibold text-warn hover:bg-warn/10">{t("fileviewer.overwrite")}</button>
            <button type="button" data-testid="viewer-conflict-reload" onClick={() => onDone(true)} className="rounded-md border border-line px-2 py-1 font-semibold text-ink2 hover:bg-panel2">{t("fileviewer.discardMine")}</button>
          </div>
        </div>
      )}
      <textarea
        ref={area} data-testid="viewer-textarea" aria-label={t("fileviewer.editorLabel", { name: file.name })} value={text ?? ""} disabled={text === null || busy} spellCheck={kind === "markdown" || kind === "text"}
        onChange={(e) => setText(e.target.value)} onKeyDown={(e) => { if ((e.metaKey || e.ctrlKey) && e.key === "Enter") { e.preventDefault(); save(file.current_version); } }}
        className="min-h-[260px] flex-1 resize-none rounded-lg border border-line bg-panel2 p-2.5 font-mono text-[12px] leading-[1.55] text-ink outline-none focus:border-accent"
      />
      {err && <div role="alert" className="text-[11px] text-err">{errorText({ code: err })}</div>}
      <div className="flex items-center gap-2">
        <button type="submit" data-testid="viewer-save" disabled={busy || text === null} className="rounded-md border border-accent bg-accent px-3 py-1.5 text-xs font-semibold text-white hover:bg-accent-hover disabled:opacity-40">
          {busy ? t("fileviewer.saving") : t("fileviewer.save")}
        </button>
        <button type="button" data-testid="viewer-cancel" disabled={busy} onClick={() => onDone(false)} className="rounded-md border border-line px-3 py-1.5 text-xs font-medium text-ink2 hover:bg-panel2">{t("fileviewer.cancel")}</button>
        <span className="ml-auto text-[10.5px] text-mute">{t("fileviewer.saveHint", { v: file.current_version + 1 })}</span>
      </div>
    </form>
  );
}
