import {
  ArrowUpRight,
  Camera,
  Check,
  Copy,
  Download,
  LayoutGrid,
  Maximize2,
  Pencil,
  Redo2,
  Scan,
  Square,
  Trash2,
  Type,
  Undo2,
  X,
} from "lucide-react";
import { useCallback, useEffect, useRef, useState } from "react";
import {
  MAX_HISTORY_STEPS,
  clamp,
  dragRect,
  drawAnnotations,
  drawCropOverlay,
  handleAt,
  initialCrop,
  moveRect,
  normalizeRect,
  pointInRect,
  renderResult,
  resizeRect,
  type Annotation,
  type ArrowAnnotation,
  type BlurAnnotation,
  type EditorTool,
  type PenAnnotation,
  type Point,
  type Rect,
  type RectAnnotation,
  type ResizeHandle,
} from "@/lib/capture-editor";

export type EditorFinishResult = { image: string; width: number; height: number };
export type NewCaptureResult = { ok: true } | { ok: false; message: string };

type Props = {
  imageSrc: string;
  width: number;
  height: number;
  onCancel: () => void;
  onFinish: (result: EditorFinishResult) => void;
  onNewCapture?: () => Promise<NewCaptureResult>;
};

type History = {
  past: Annotation[][];
  present: Annotation[];
  future: Annotation[][];
};

type Interaction =
  | { kind: "crop-draw"; start: Point }
  | { kind: "crop-move"; start: Point; origin: Rect }
  | { kind: "crop-resize"; handle: ResizeHandle; origin: Rect }
  | { kind: "pen"; annotation: PenAnnotation }
  | {
      kind: "shape";
      annotation: ArrowAnnotation | RectAnnotation | BlurAnnotation;
    };

type TextDraft = { x: number; y: number; left: number; top: number; value: string };

const COLORS = [
  { value: "#ff5a6e", label: "Vermelho" },
  { value: "#ffb224", label: "Âmbar" },
  { value: "#3ddc97", label: "Verde" },
  { value: "#4d9fff", label: "Azul" },
  { value: "#ffffff", label: "Branco" },
] as const;

const TOOLS: { id: EditorTool; label: string; icon: typeof Pencil }[] = [
  { id: "pen", label: "Caneta", icon: Pencil },
  { id: "arrow", label: "Seta", icon: ArrowUpRight },
  { id: "rect", label: "Retângulo", icon: Square },
  { id: "blur", label: "Desfoque", icon: LayoutGrid },
  { id: "text", label: "Texto", icon: Type },
];

const BTN =
  "inline-flex items-center justify-center gap-1.5 rounded-lg border border-white/10 bg-white/[0.04] px-3 py-1.5 text-xs font-medium text-slate-200 transition hover:bg-white/[0.09] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#111217] disabled:cursor-not-allowed disabled:opacity-40";
const BTN_ACTIVE = "border-violet-400/70 bg-violet-500/25 text-violet-50";
const ICON_BTN =
  "inline-flex h-8 w-8 items-center justify-center rounded-lg border border-white/10 bg-white/[0.04] text-slate-200 transition hover:bg-white/[0.09] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#111217] disabled:cursor-not-allowed disabled:opacity-40";

function pushHistory(history: History, next: Annotation[]): History {
  const past =
    history.past.length >= MAX_HISTORY_STEPS
      ? [...history.past.slice(1), history.present]
      : [...history.past, history.present];
  return { past, present: next, future: [] };
}

export function ScreenCaptureEditor({
  imageSrc,
  width,
  height,
  onCancel,
  onFinish,
  onNewCapture,
}: Props) {
  const dialogRef = useRef<HTMLDivElement>(null);
  const canvasRef = useRef<HTMLCanvasElement>(null);
  const canvasWrapRef = useRef<HTMLDivElement>(null);
  const textInputRef = useRef<HTMLInputElement>(null);
  const interactionRef = useRef<Interaction | null>(null);
  const toastTimer = useRef<ReturnType<typeof setTimeout> | null>(null);
  const [loadedImage, setLoadedImage] = useState<HTMLImageElement | null>(null);
  const [dims, setDims] = useState({ width: Math.max(1, width), height: Math.max(1, height) });
  const [scale, setScale] = useState(1);
  const [tool, setTool] = useState<EditorTool>("pen");
  const [selectionMode, setSelectionMode] = useState<"full" | "area">("full");
  const [crop, setCrop] = useState<Rect>(() =>
    initialCrop(Math.max(1, width), Math.max(1, height)),
  );
  const [color, setColor] = useState<string>(COLORS[0].value);
  const [strokeWidth, setStrokeWidth] = useState(4);
  const [history, setHistory] = useState<History>({ past: [], present: [], future: [] });
  const [draft, setDraft] = useState<Annotation | null>(null);
  const [textDraft, setTextDraft] = useState<TextDraft | null>(null);
  const [toast, setToast] = useState<{ kind: "ok" | "error"; text: string } | null>(null);
  const [copyBusy, setCopyBusy] = useState(false);
  const [newBusy, setNewBusy] = useState(false);

  const annotations = history.present;
  const showCrop = tool === "select" && selectionMode === "area";

  const showToast = useCallback((kind: "ok" | "error", text: string) => {
    setToast({ kind, text });
    if (toastTimer.current) clearTimeout(toastTimer.current);
    toastTimer.current = setTimeout(
      () => setToast(null),
      kind === "ok" ? 2600 : 4500,
    );
  }, []);

  useEffect(
    () => () => {
      if (toastTimer.current) clearTimeout(toastTimer.current);
    },
    [],
  );

  /** Carrega a imagem estática e ajusta as dimensões reais. */
  useEffect(() => {
    let alive = true;
    const img = new Image();
    img.onload = () => {
      if (!alive) return;
      const w = img.naturalWidth > 0 ? img.naturalWidth : width;
      const h = img.naturalHeight > 0 ? img.naturalHeight : height;
      setLoadedImage(img);
      setDims({ width: Math.max(1, w), height: Math.max(1, h) });
      setCrop(initialCrop(Math.max(1, w), Math.max(1, h)));
    };
    img.onerror = () => {
      if (alive) showToast("error", "Não foi possível abrir a imagem da captura.");
    };
    img.src = imageSrc;
    return () => {
      alive = false;
      img.onload = null;
      img.onerror = null;
    };
  }, [imageSrc, width, height, showToast]);

  /** Foco inicial no diálogo e devolução do foco ao fechar. */
  useEffect(() => {
    const previous = document.activeElement as HTMLElement | null;
    dialogRef.current?.focus();
    return () => {
      previous?.focus?.();
    };
  }, []);

  /** Acompanha o tamanho exibido do canvas para alças e traços proporcionais. */
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !loadedImage || typeof ResizeObserver === "undefined") return;
    const update = () => {
      const rect = canvas.getBoundingClientRect();
      if (rect.width > 0 && canvas.width > 0) {
        const next = rect.width / canvas.width;
        setScale((current) => (Math.abs(current - next) > 0.001 ? next : current));
      }
    };
    update();
    const observer = new ResizeObserver(update);
    observer.observe(canvas);
    return () => observer.disconnect();
  }, [loadedImage, dims.width, dims.height]);

  /** Redesenha a pré-visualização completa a cada mudança. */
  useEffect(() => {
    const canvas = canvasRef.current;
    if (!canvas || !loadedImage) return;
    canvas.width = dims.width;
    canvas.height = dims.height;
    const ctx = canvas.getContext("2d");
    if (!ctx) return;
    ctx.clearRect(0, 0, canvas.width, canvas.height);
    ctx.drawImage(loadedImage, 0, 0, canvas.width, canvas.height);
    drawAnnotations(ctx, draft ? [...annotations, draft] : annotations);
    if (showCrop) {
      drawCropOverlay(ctx, crop, canvas.width, canvas.height, scale);
    }
  }, [loadedImage, dims, annotations, draft, showCrop, crop, scale]);

  const commit = useCallback(
    (next: Annotation[]) => {
      setHistory((current) => pushHistory(current, next));
    },
    [],
  );

  const undo = useCallback(() => {
    setDraft(null);
    setHistory((current) => {
      if (!current.past.length) return current;
      const previous = current.past[current.past.length - 1]!;
      return {
        past: current.past.slice(0, -1),
        present: previous,
        future: [current.present, ...current.future],
      };
    });
  }, []);

  const redo = useCallback(() => {
    setDraft(null);
    setHistory((current) => {
      const next = current.future[0];
      if (!next) return current;
      return {
        past: [...current.past, current.present],
        present: next,
        future: current.future.slice(1),
      };
    });
  }, []);

  const removeLast = useCallback(() => {
    setDraft(null);
    setHistory((current) => {
      if (!current.present.length) return current;
      return pushHistory(current, current.present.slice(0, -1));
    });
  }, []);

  const cancelTextDraft = useCallback(() => {
    setTextDraft(null);
  }, []);

  const commitTextDraft = useCallback(() => {
    if (!textDraft) return;
    const value = textDraft.value.trim();
    if (value) {
      const fontSize = Math.max(16, strokeWidth * 5);
      const annotation: Annotation = {
        id: crypto.randomUUID(),
        type: "text",
        color,
        text: value,
        fontSize,
        at: { x: textDraft.x, y: textDraft.y },
      };
      commit([...annotations, annotation]);
    }
    setTextDraft(null);
  }, [annotations, color, commit, strokeWidth, textDraft]);

  /** Atalhos: Escape fecha (ou cancela o texto) e Ctrl/Cmd+Z desfaz; Shift refaz. */
  useEffect(() => {
    const onKey = (event: KeyboardEvent) => {
      const target = event.target as HTMLElement | null;
      const editing =
        !!target &&
        (target.tagName === "INPUT" ||
          target.tagName === "TEXTAREA" ||
          target.isContentEditable);
      if (event.key === "Escape") {
        if (editing || textDraft) {
          event.preventDefault();
          cancelTextDraft();
          return;
        }
        event.preventDefault();
        onCancel();
        return;
      }
      if (editing) return;
      const mod = event.ctrlKey || event.metaKey;
      if (!mod) return;
      const key = event.key.toLowerCase();
      if (key === "z") {
        event.preventDefault();
        if (event.shiftKey) redo();
        else undo();
      } else if (key === "y") {
        event.preventDefault();
        redo();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [cancelTextDraft, onCancel, redo, textDraft, undo]);

  /** Foca o campo de texto assim que ele aparece. */
  const textOpen = textDraft !== null;
  useEffect(() => {
    if (!textOpen) return;
    if (document.activeElement !== textInputRef.current) {
      textInputRef.current?.focus();
      textInputRef.current?.select();
    }
  }, [textOpen]);

  function toImagePoint(canvas: HTMLCanvasElement, event: React.PointerEvent<HTMLCanvasElement>): Point {
    const rect = canvas.getBoundingClientRect();
    const rw = rect.width > 0 ? rect.width : 1;
    const rh = rect.height > 0 ? rect.height : 1;
    return {
      x: clamp(((event.clientX - rect.left) / rw) * canvas.width, 0, canvas.width),
      y: clamp(((event.clientY - rect.top) / rh) * canvas.height, 0, canvas.height),
    };
  }

  function chooseTool(next: EditorTool) {
    if (textDraft) commitTextDraft();
    if (next === "select") {
      if (selectionMode === "full") setSelectionMode("area");
      setTool("select");
      return;
    }
    setTool(next);
  }

  function chooseAreaMode() {
    if (textDraft) commitTextDraft();
    setSelectionMode("area");
    setTool("select");
  }

  function chooseFullImage() {
    if (textDraft) commitTextDraft();
    setSelectionMode("full");
    if (tool === "select") setTool("pen");
  }

  function onPointerDown(event: React.PointerEvent<HTMLCanvasElement>) {
    if (event.pointerType === "mouse" && event.button !== 0) return;
    const canvas = event.currentTarget;
    const p = toImagePoint(canvas, event);

    if (tool === "text") {
      if (textDraft) {
        commitTextDraft();
        return;
      }
      // Evita que o foco padrão do clique no canvas feche o campo recém-aberto.
      event.preventDefault();
      const wrapRect = canvasWrapRef.current?.getBoundingClientRect();
      if (!wrapRect) return;
      setTextDraft({
        x: p.x,
        y: p.y,
        left: event.clientX - wrapRect.left,
        top: event.clientY - wrapRect.top,
        value: "",
      });
      return;
    }

    try {
      canvas.setPointerCapture(event.pointerId);
    } catch {
      // captura de ponteiro indisponível
    }

    if (tool === "select") {
      if (selectionMode !== "area") return;
      const tolerance = Math.max(6, 12 / scale);
      const hit = handleAt(p, crop, tolerance);
      if (hit) {
        interactionRef.current = { kind: "crop-resize", handle: hit, origin: crop };
        return;
      }
      if (pointInRect(p, crop)) {
        interactionRef.current = { kind: "crop-move", start: p, origin: crop };
        return;
      }
      interactionRef.current = { kind: "crop-draw", start: p };
      return;
    }

    const id = crypto.randomUUID();
    if (tool === "pen") {
      const annotation: PenAnnotation = {
        id,
        type: "pen",
        color,
        width: strokeWidth,
        points: [p],
      };
      interactionRef.current = { kind: "pen", annotation };
      setDraft(annotation);
    } else if (tool === "arrow" || tool === "rect") {
      const annotation: ArrowAnnotation | RectAnnotation = {
        id,
        type: tool,
        color,
        width: strokeWidth,
        from: p,
        to: p,
      };
      interactionRef.current = { kind: "shape", annotation };
      setDraft(annotation);
    } else if (tool === "blur") {
      const annotation: BlurAnnotation = { id, type: "blur", from: p, to: p };
      interactionRef.current = { kind: "shape", annotation };
      setDraft(annotation);
    }
  }

  function onPointerMove(event: React.PointerEvent<HTMLCanvasElement>) {
    const interaction = interactionRef.current;
    if (!interaction) return;
    const p = toImagePoint(event.currentTarget, event);
    if (interaction.kind === "crop-draw") {
      setCrop(dragRect(interaction.start, p, dims.width, dims.height));
    } else if (interaction.kind === "crop-move") {
      setCrop(
        moveRect(
          interaction.origin,
          p.x - interaction.start.x,
          p.y - interaction.start.y,
          dims.width,
          dims.height,
        ),
      );
    } else if (interaction.kind === "crop-resize") {
      setCrop(
        resizeRect(interaction.origin, interaction.handle, p, dims.width, dims.height),
      );
    } else if (interaction.kind === "pen") {
      const points = interaction.annotation.points;
      const last = points[points.length - 1];
      const minStep = Math.max(1, 1.5 / Math.max(scale, 0.001));
      if (last && Math.hypot(p.x - last.x, p.y - last.y) < minStep) return;
      points.push(p);
      setDraft({ ...interaction.annotation, points: [...points] });
    } else {
      interaction.annotation.to = p;
      setDraft({ ...interaction.annotation });
    }
  }

  function endInteraction(event: React.PointerEvent<HTMLCanvasElement>, cancelled: boolean) {
    const interaction = interactionRef.current;
    interactionRef.current = null;
    try {
      event.currentTarget.releasePointerCapture(event.pointerId);
    } catch {
      // já liberado
    }
    if (!interaction) return;
    setDraft(null);
    if (cancelled) return;
    if (interaction.kind === "pen") {
      if (interaction.annotation.points.length > 1) {
        commit([...annotations, interaction.annotation]);
      }
    } else if (interaction.kind === "shape") {
      const a = interaction.annotation;
      if (a.type === "blur") {
        const rect = normalizeRect(a.from, a.to);
        if (rect.width >= 4 && rect.height >= 4) commit([...annotations, a]);
      } else if (Math.hypot(a.to.x - a.from.x, a.to.y - a.from.y) >= 3) {
        commit([...annotations, a]);
      }
    }
  }

  function buildCanvas(): HTMLCanvasElement | null {
    if (!loadedImage) return null;
    return renderResult(
      loadedImage,
      dims.width,
      dims.height,
      annotations,
      selectionMode === "area" ? crop : null,
    );
  }

  async function copyImage() {
    if (copyBusy) return;
    const canvas = buildCanvas();
    if (!canvas) return;
    setCopyBusy(true);
    try {
      const blob = await new Promise<Blob | null>((resolve) => {
        canvas.toBlob((result) => resolve(result), "image/png");
      });
      if (!blob) throw new Error("sem PNG");
      if (
        typeof navigator === "undefined" ||
        !navigator.clipboard ||
        typeof navigator.clipboard.write !== "function" ||
        typeof ClipboardItem === "undefined"
      ) {
        throw new Error("clipboard indisponível");
      }
      await navigator.clipboard.write([new ClipboardItem({ "image/png": blob })]);
      showToast("ok", "Imagem copiada para a área de transferência.");
    } catch {
      showToast(
        "error",
        "O navegador bloqueou a cópia. Use Baixar PNG ou permita a área de transferência.",
      );
    } finally {
      setCopyBusy(false);
    }
  }

  function downloadPng() {
    const canvas = buildCanvas();
    if (!canvas) return;
    try {
      const url = canvas.toDataURL("image/png");
      const link = document.createElement("a");
      const stamp = new Date().toISOString().replace(/[:.]/g, "-").slice(0, 19);
      link.href = url;
      link.download = `jarvis-captura-${stamp}.png`;
      document.body.appendChild(link);
      link.click();
      link.remove();
      showToast("ok", "PNG baixado.");
    } catch {
      showToast("error", "O navegador bloqueou o download. Tente de novo.");
    }
  }

  function finish() {
    const canvas = buildCanvas();
    if (!canvas) return;
    try {
      const image = canvas.toDataURL("image/png");
      onFinish({ image, width: canvas.width, height: canvas.height });
    } catch {
      showToast("error", "Não foi possível gerar a imagem final.");
    }
  }

  async function handleNewCapture() {
    if (!onNewCapture || newBusy) return;
    if (textDraft) commitTextDraft();
    setNewBusy(true);
    try {
      const result = await onNewCapture();
      if (!result.ok) showToast("error", result.message);
    } finally {
      setNewBusy(false);
    }
  }

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/70 p-3 backdrop-blur-sm sm:p-4"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) {
          if (textDraft) {
            commitTextDraft();
            return;
          }
          onCancel();
        }
      }}
    >
      <div
        ref={dialogRef}
        role="dialog"
        aria-modal="true"
        aria-labelledby="capture-editor-title"
        tabIndex={-1}
        className="flex h-[min(92vh,900px)] w-[min(96vw,1280px)] flex-col overflow-hidden rounded-2xl border border-white/10 bg-[#111217] font-sans text-slate-100 shadow-2xl shadow-black/70 outline-none max-sm:h-[98dvh] max-sm:w-[98vw] max-sm:rounded-xl"
      >
        {/* Cabeçalho */}
        <header className="flex flex-wrap items-center gap-2 border-b border-white/10 bg-[#15161d] px-4 py-3 sm:px-5">
          <div className="min-w-0 flex-1">
            <h2
              id="capture-editor-title"
              className="truncate text-sm font-semibold tracking-tight text-white"
            >
              Editar captura
            </h2>
            <p className="mt-0.5 truncate text-[11px] text-slate-400" aria-live="polite">
              {dims.width} × {dims.height} px
              {selectionMode === "area"
                ? ` · recorte ${Math.round(crop.width)} × ${Math.round(crop.height)} px`
                : " · imagem inteira"}
            </p>
          </div>
          {onNewCapture && (
            <button
              type="button"
              onClick={() => void handleNewCapture()}
              disabled={newBusy}
              className={BTN}
            >
              <Camera size={14} aria-hidden="true" />
              {newBusy ? "Abrindo seletor…" : "Nova captura"}
            </button>
          )}
          <button
            type="button"
            onClick={onCancel}
            aria-label="Fechar editor de captura"
            className={ICON_BTN}
          >
            <X size={16} aria-hidden="true" />
          </button>
        </header>

        {/* Ferramentas */}
        <div className="space-y-2 border-b border-white/10 bg-[#13141a] px-4 py-2.5 sm:px-5">
          <div className="flex flex-wrap items-center gap-1.5" role="toolbar" aria-label="Ferramentas de edição">
            <button
              type="button"
              onClick={chooseAreaMode}
              aria-pressed={selectionMode === "area"}
              className={`${BTN} ${selectionMode === "area" ? BTN_ACTIVE : ""}`}
            >
              <Scan size={14} aria-hidden="true" />
              Selecionar área
            </button>
            <button
              type="button"
              onClick={chooseFullImage}
              aria-pressed={selectionMode === "full"}
              className={`${BTN} ${selectionMode === "full" ? BTN_ACTIVE : ""}`}
            >
              <Maximize2 size={14} aria-hidden="true" />
              Imagem inteira
            </button>
            <span aria-hidden="true" className="mx-1 hidden h-5 w-px bg-white/10 sm:block" />
            <div className="flex flex-wrap items-center gap-1" role="group" aria-label="Ferramenta de desenho">
              {TOOLS.map((item) => {
                const Icon = item.icon;
                const active = tool === item.id;
                return (
                  <button
                    key={item.id}
                    type="button"
                    onClick={() => chooseTool(item.id)}
                    aria-pressed={active}
                    title={item.label}
                    aria-label={item.label}
                    className={`${BTN} ${active ? BTN_ACTIVE : ""}`}
                  >
                    <Icon size={14} aria-hidden="true" />
                    <span className="max-sm:sr-only">{item.label}</span>
                  </button>
                );
              })}
            </div>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            <div className="flex items-center gap-1.5" role="group" aria-label="Cor da anotação">
              {COLORS.map((item) => (
                <button
                  key={item.value}
                  type="button"
                  onClick={() => setColor(item.value)}
                  aria-label={`Cor ${item.label.toLowerCase()}`}
                  aria-pressed={color.toLowerCase() === item.value.toLowerCase()}
                  title={item.label}
                  className={`h-6 w-6 rounded-full border-2 transition focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-400 focus-visible:ring-offset-2 focus-visible:ring-offset-[#13141a] ${
                    color.toLowerCase() === item.value.toLowerCase()
                      ? "scale-110 border-white"
                      : "border-white/25 hover:border-white/60"
                  }`}
                  style={{ backgroundColor: item.value }}
                />
              ))}
              <input
                type="color"
                aria-label="Outra cor"
                value={color}
                onChange={(event) => setColor(event.target.value)}
                className="h-6 w-7 cursor-pointer rounded border border-white/15 bg-transparent p-0"
              />
            </div>

            <label className="flex items-center gap-2 text-[11px] text-slate-300">
              <span>Espessura</span>
              <input
                type="range"
                min={2}
                max={16}
                step={1}
                value={strokeWidth}
                onChange={(event) => setStrokeWidth(Number(event.target.value))}
                aria-label="Espessura do traço"
                className="h-1 w-24 cursor-pointer accent-violet-400"
              />
              <span className="w-7 tabular-nums text-slate-400">{strokeWidth}px</span>
            </label>

            <span aria-hidden="true" className="mx-1 hidden h-5 w-px bg-white/10 sm:block" />

            <div className="flex items-center gap-1" role="group" aria-label="Histórico de anotações">
              <button
                type="button"
                onClick={undo}
                disabled={history.past.length === 0}
                aria-label="Desfazer (Ctrl+Z)"
                title="Desfazer (Ctrl+Z)"
                className={ICON_BTN}
              >
                <Undo2 size={14} aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={redo}
                disabled={history.future.length === 0}
                aria-label="Refazer (Ctrl+Shift+Z)"
                title="Refazer (Ctrl+Shift+Z)"
                className={ICON_BTN}
              >
                <Redo2 size={14} aria-hidden="true" />
              </button>
              <button
                type="button"
                onClick={removeLast}
                disabled={annotations.length === 0}
                aria-label="Remover última anotação"
                title="Remover última anotação"
                className={ICON_BTN}
              >
                <Trash2 size={14} aria-hidden="true" />
              </button>
            </div>
          </div>
        </div>

        {/* Área de trabalho */}
        <div className="flex min-h-0 flex-1 items-center justify-center overflow-hidden bg-[#0a0b10] p-3 sm:p-4">
          <div
            ref={canvasWrapRef}
            className="relative inline-flex max-h-full max-w-full items-center justify-center"
          >
            <canvas
              ref={canvasRef}
              onPointerDown={onPointerDown}
              onPointerMove={onPointerMove}
              onPointerUp={(event) => endInteraction(event, false)}
              onPointerCancel={(event) => endInteraction(event, true)}
              aria-label={
                tool === "select"
                  ? "Imagem da captura com área de recorte. Arraste as alças para redimensionar."
                  : `Imagem da captura. Ferramenta atual: ${TOOLS.find((item) => item.id === tool)?.label ?? tool}.`
              }
              className={`block max-h-full max-w-full touch-none rounded-md select-none ${
                tool === "select" ? "cursor-move" : tool === "text" ? "cursor-text" : "cursor-crosshair"
              }`}
              style={{ maxHeight: "calc(min(92vh, 900px) - 200px)" }}
            />
            {textDraft && (
              <input
                ref={textInputRef}
                value={textDraft.value}
                onChange={(event) =>
                  setTextDraft((current) =>
                    current ? { ...current, value: event.target.value } : current,
                  )
                }
                onBlur={() => commitTextDraft()}
                onKeyDown={(event) => {
                  if (event.key === "Enter" && !event.shiftKey) {
                    event.preventDefault();
                    commitTextDraft();
                  } else if (event.key === "Escape") {
                    event.preventDefault();
                    event.stopPropagation();
                    setTextDraft(null);
                  }
                }}
                aria-label="Texto da anotação"
                placeholder="Digite o texto…"
                maxLength={200}
                className="absolute z-20 min-w-36 rounded-md border border-violet-400 bg-[#12131a]/95 px-2 py-1 text-sm shadow-lg outline-none focus-visible:ring-2 focus-visible:ring-violet-400"
                style={{ left: textDraft.left, top: textDraft.top, color }}
              />
            )}
          </div>
        </div>

        {/* Rodapé */}
        <footer className="flex flex-wrap items-center justify-between gap-2 border-t border-white/10 bg-[#15161d] px-4 py-3 sm:px-5">
          <div className="min-h-5 text-xs" aria-live="polite">
            {toast && (
              <span
                role={toast.kind === "error" ? "alert" : "status"}
                className={
                  toast.kind === "error"
                    ? "inline-flex items-center gap-1.5 text-rose-300"
                    : "inline-flex items-center gap-1.5 text-emerald-300"
                }
              >
                {toast.kind === "ok" ? (
                  <Check size={14} aria-hidden="true" />
                ) : (
                  <X size={14} aria-hidden="true" />
                )}
                {toast.text}
              </span>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            <button type="button" onClick={onCancel} className={BTN}>
              Cancelar
            </button>
            <button
              type="button"
              onClick={() => void copyImage()}
              disabled={!loadedImage || copyBusy}
              className={BTN}
            >
              <Copy size={14} aria-hidden="true" />
              {copyBusy ? "Copiando…" : "Copiar imagem"}
            </button>
            <button
              type="button"
              onClick={downloadPng}
              disabled={!loadedImage}
              className={BTN}
            >
              <Download size={14} aria-hidden="true" />
              Baixar PNG
            </button>
            <button
              type="button"
              onClick={finish}
              disabled={!loadedImage}
              className="inline-flex items-center justify-center gap-1.5 rounded-lg border border-violet-400/70 bg-violet-500 px-4 py-1.5 text-xs font-semibold text-white shadow-lg shadow-violet-950/40 transition hover:bg-violet-400 focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-violet-300 focus-visible:ring-offset-2 focus-visible:ring-offset-[#15161d] disabled:cursor-not-allowed disabled:opacity-40"
            >
              <Check size={14} aria-hidden="true" />
              Concluir
            </button>
          </div>
        </footer>
      </div>
    </div>
  );
}
