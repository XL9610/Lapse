import type * as React from 'react';

export type IconName = 'play' | 'pause' | 'step-back' | 'step-fwd' | 'key' | 'key-outline' | 'step' | 'folder' | 'check' | 'done' | 'info' | 'crop' | 'arrow-right' | 'circle' | 'dot' | 'upload' | 'download' | 'sync' | 'alert' | 'external' | 'chevron-down' | 'chevron-right' | 'split' | 'image' | 'table' | 'wave' | 'sunset' | 'film' | 'wand' | 'plus' | 'minus' | 'x' | 'eye' | 'more' | 'zoom';
export type SyncState = 'unwritten' | 'written' | 'synced' | 'modified' | 'conflict';
export type KeyState = 'key' | 'interp' | 'none';

/** One frame of a sequence. `lum`/`smooth` are 0–100; `ev` is the per-frame correction in stops. */
export interface Frame { frame: number; file: string; time: string; t: number; shutter: string; iso: number; aperture: number; lum: number; smooth: number; ev: number; hg: number; changed: Array<'shutter' | 'iso' | 'aperture'> }
export interface ExposureStep { frame: number; from: string; to: string }
export interface Sequence { n: number; frames: Frame[]; keyframes: number[]; steps: ExposureStep[]; start: number; interval: number }

export interface IconProps { name: IconName; size?: number; title?: string; className?: string; style?: React.CSSProperties }
export declare function Icon(props: IconProps): React.ReactElement;

export interface ButtonProps extends React.ButtonHTMLAttributes<HTMLButtonElement> { variant?: 'default' | 'primary' | 'quiet'; size?: 'md' | 'sm'; icon?: IconName; iconRight?: IconName; pressed?: boolean }
export declare function Button(props: ButtonProps): React.ReactElement;

export interface MenuItem { label: string; icon?: IconName; hint?: string; hintTone?: 'attention'; disabled?: boolean; tone?: 'danger'; shortcut?: string; title?: string; onSelect?: () => void }
export interface MenuProps { items: Array<MenuItem | '-'>; label?: string; icon?: IconName; variant?: 'default' | 'quiet'; size?: 'md' | 'sm'; align?: 'right' | 'left'; up?: boolean; defaultOpen?: boolean; className?: string; children?: React.ReactNode }
export declare function Menu(props: MenuProps): React.ReactElement;

export interface SegmentedOption { value: string | number; label?: string; icon?: IconName; title?: string }
export interface SegmentedControlProps { options: SegmentedOption[]; value?: string | number; defaultValue?: string | number; onChange?: (value: string | number) => void; size?: 'md' | 'sm'; label?: string; className?: string }
export declare function SegmentedControl(props: SegmentedControlProps): React.ReactElement;

export interface WorkflowStep { key: string; label: string }
export interface WorkflowStepsProps { current: string | number; steps?: WorkflowStep[]; done?: string[]; onSelect?: (key: string, index: number) => void; className?: string }
export declare function WorkflowSteps(props: WorkflowStepsProps): React.ReactElement;

export interface PanelSectionProps { title: React.ReactNode; meta?: React.ReactNode; metaTone?: 'attention'; actions?: React.ReactNode; open?: boolean; defaultOpen?: boolean; onToggle?: (open: boolean) => void; flush?: boolean; className?: string; children?: React.ReactNode }
export declare function PanelSection(props: PanelSectionProps): React.ReactElement;

export interface SyncBadgeProps { state: SyncState; count?: number; label?: string; compact?: boolean; onClick?: () => void; action?: string; title?: string; className?: string }
export declare function SyncBadge(props: SyncBadgeProps): React.ReactElement;

export interface ExifReadoutProps { shutter?: string; iso?: number; aperture?: number; ev?: number; lum?: number; time?: string; changed?: Array<'shutter' | 'iso' | 'aperture'>; layout?: 'inline' | 'stack'; overlay?: boolean; className?: string }
export declare function ExifReadout(props: ExifReadoutProps): React.ReactElement;

export interface ParamSliderProps { label: string; min?: number; max?: number; step?: number; decimals?: number; value?: number; defaultValue?: number; resetValue?: number; onChange?: (value: number) => void; bipolar?: boolean; unit?: string; format?: (value: number) => string; track?: 'temp' | 'tint'; keyState?: KeyState; onKeyToggle?: () => void; readOnly?: boolean; pending?: number | null; changed?: boolean; disabled?: boolean; className?: string }
export declare function ParamSlider(props: ParamSliderProps): React.ReactElement;

export interface ProgressProps { value: number; label?: string; detail?: React.ReactNode; inline?: boolean; className?: string }
export declare function Progress(props: ProgressProps): React.ReactElement;

export interface ViewerProps { frame?: number; data?: Sequence; t?: number; mode?: 'original' | 'preview' | 'split'; defaultMode?: 'original' | 'preview' | 'split'; onModeChange?: (mode: string) => void; playing?: boolean; onPlay?: () => void; onPrev?: () => void; onNext?: () => void; fps?: number; ev?: number; exposureOffset?: number; toolbar?: boolean; info?: boolean; defaultInfo?: boolean; onInfoChange?: (on: boolean) => void; crop?: boolean; defaultCrop?: boolean; onCropChange?: (on: boolean) => void; sourceAspect?: number; outputAspect?: number; hotkeys?: boolean; className?: string; style?: React.CSSProperties }
export declare function Viewer(props: ViewerProps): React.ReactElement;

export interface FilmStripProps { current?: number; onSelect?: (frame: number) => void; step?: number; count?: number; attention?: number[]; data?: Sequence; className?: string }
export declare function FilmStrip(props: FilmStripProps): React.ReactElement;

export interface LumaTimelineProps { playhead?: number; defaultPlayhead?: number; onSeek?: (frame: number) => void; height?: number; data?: Sequence; selectedKey?: number; snap?: boolean; title?: string; header?: boolean; meta?: React.ReactNode; estimate?: boolean; range?: [number, number]; rangeLabel?: string; attention?: number[]; className?: string; style?: React.CSSProperties }
export declare function LumaTimeline(props: LumaTimelineProps): React.ReactElement;

export interface FrameTableProps { data?: Sequence; from?: number; count?: number; rows?: Frame[]; selected?: number; defaultSelected?: number; onSelect?: (frame: number) => void; exposureOffset?: number; syncOf?: (frame: Frame) => SyncState; height?: number; className?: string }
export declare function FrameTable(props: FrameTableProps): React.ReactElement;

export interface LightroomBridgeProps { state?: SyncState; count?: number; folder?: string; defaultExpanded?: boolean; menuOpen?: boolean; plugin?: { installed: boolean; version?: string } | null; onReload?: () => void; onWrite?: () => void; onReveal?: () => void; className?: string }
export declare function LightroomBridge(props: LightroomBridgeProps): React.ReactElement;

/** Procedural placeholder photo (sea, island, cone mountain) for a moment `t` (0 = day, 1 = night). Replace with real thumbnails. */
export declare function Scene(props: { t: number; thumb?: boolean }): React.ReactElement;
/** A deterministic 1,248-frame day-to-night holy-grail sequence for demos and previews. */
export declare function demoSequence(n?: number, opts?: { seed?: number; start?: number; interval?: number }): Sequence;
/** The frame range a FilmStrip covers, for LumaTimeline's `range`. */
export declare function filmRange(current: number, count: number, step: number, n: number): [number, number];

declare global {
  interface Window {
    Lapse: {
      Icon: typeof Icon; Button: typeof Button; Menu: typeof Menu; SegmentedControl: typeof SegmentedControl; WorkflowSteps: typeof WorkflowSteps;
      PanelSection: typeof PanelSection; SyncBadge: typeof SyncBadge; ExifReadout: typeof ExifReadout; ParamSlider: typeof ParamSlider;
      Progress: typeof Progress; Viewer: typeof Viewer; FilmStrip: typeof FilmStrip; LumaTimeline: typeof LumaTimeline;
      FrameTable: typeof FrameTable; LightroomBridge: typeof LightroomBridge; Scene: typeof Scene; demoSequence: typeof demoSequence; filmRange: typeof filmRange;
      format: { signed(v: number, decimals: number): string; clock(seconds: number): string; pad(n: number, width: number): string; thousands(n: number): string; syncLabel(state: SyncState, count?: number): string };
      WORKFLOW_STEPS: WorkflowStep[];
    }
  }
}
