# queuetie design system

Use this reference for new components and changes to existing UI. The shared implementation lives in design-system.css. Review fictional examples at /design-system on a local manager.

## Brand and surfaces

Use lowercase queuetie, the system font, warm off-white light backgrounds and cream surfaces, and olive dark surfaces. Reuse the dashboard semantic color variables for canvas, panel, raised surface, text, muted text, border, accent, warning and danger. Rendering is blue, Ready to review purple, Done green, Queued neutral, and Needs attention uses alert colors. Always include a text label.

## Functional typography

Sizes below use a 16 px reference and scale with browser preferences. Use the corresponding type and line tokens, never a new size chosen for an individual component.

| Role | Size / line height | Weight |
| --- | --- | --- |
| Page title | 28 / 34 | 700 |
| Dialog title | 20 / 26 | 650 |
| Section heading | 16 / 22 | 650 |
| Job name | 15 / 21 | 600 |
| Description and body | 14 / 20 | 400 |
| Controls and notification messages | 13 / 18 | 500 |
| Labels and badges | 12 / 16 | 600 |
| Metadata and timestamps | 12 / 16 | 400 |

Descriptions align left. Counts, durations and progress use tabular numerals. Long job names get the full card width and wrap at words, with emergency breaks for unbroken filenames.

## Geometry and behavior

Use the 4 px spacing scale. Related controls have 8 px gaps, card sections 12 px, card padding 16 px and major sections 24 px. Desktop controls are 36 px high. Touch and icon targets are at least 44 px. Center icons and align control baselines. Use existing panel and control radius tokens, visible focus rings and reserved scrollbar gutters.

Cards have a badge-and-tools header, then the full-width name, progress, description and actions. Put reorder and collapse controls at the header’s trailing edge. Only eligible queued jobs expose reorder. Collapsed cards expand on their surface and collapse using the chevron.

Dialogs preserve summary and tabs while content scrolls. Empty notification states use 16 px horizontal and 24 px vertical padding without paragraph margins. Popover menus overlay content without shifting geometry. Use primary, secondary, quiet and danger actions consistently.

Use existing motion-duration, motion-exit and motion-easing tokens. Respect Reduce Motion. Preserve keyboard focus through updates.

## Notification semantics

Category describes the subject and severity describes the outcome. Render includes render progress and outcomes. System includes workers, manager updates and storage. Info includes priority and queue movement. Neutral, success, warning and error each use semantic colors and visible text. Show the same message and category in history, toast and system alert. Retain the existing user preference groups.

## Review checklist

Compare both themes, narrow and desktop sizes, short windows, long names and 200 percent zoom. Check keyboard navigation, touch targets, disabled states, errors, focus, scroll gutters and reduced motion. Compare recurring controls with the component reference before publication.

## Card icons and Queue toolbar

Card badges override inherited alignment and center on the same axis as the trailing grab and chevron targets. Use 18 px icons with matching stroke weights inside 44 px targets. The full-width name begins 8 px below the header. Priority uses a flag and Job details uses a circled information icon. High priority has a warning accent and filled flag, Low is muted, and Normal is neutral. Provide accessible names and hover/focus tooltips. Keep text choices in the priority popover.

The Queue toolbar has its own raised container with 12 px padding. Desktop uses a single grid for All jobs, flexible search, reserved Stage, Sort and List/Board. At widths up to 850 px, filters/search occupy row one, Stage/Sort row two and List/Board row three. At 360 px and below, Stage and Sort each have their own row. Reserve Stage space in List. Controls do not remount during view changes.

## Compact toolbar and header refinement

All jobs uses its content width and Search fills the remaining row. Desktop places Sort and the segmented List/Board switch on the same row. Mobile uses filters/search on row one and Sort beside List/Board on row two. Stage appears only in horizontally scrolling Board views, on a full-width third row. List removes the Stage placeholder. All fields are constrained to their grid cells.

Online and the bell stay in one header group. Narrow headers use brand and connection controls on row one, a full-width queue selector on row two and navigation on row three.

## Chevron insets

Use --chevron-inset (12 px) for select arrows and reserve an additional 24 px of trailing text space. Keep native select interaction and restore its native arrow in forced-colors mode. Card headers use a flexible badge column and an automatic tools column, with centered 44 px targets. Badges wrap within available space instead of pushing tools beyond the card content edge.

## Compact Queue surface

At mobile widths use abbreviated single-line card badges at 11/14 px. Full status names remain in tooltips, accessible names, filters and details. Card headers wrap tools as a group when necessary. The compact Queue strip exposes status/count, List/Board and a controls icon. Stage stays visible only in Board. Search, Sort and the expanded overview live in a native modal bottom sheet so opening controls does not reduce Board height. Preserve existing control nodes and drafts when moving between responsive layouts.

## Mobile density

At widths up to 850 px, use page titles at 20/26 px, dialog titles at 18/24, section headings at 15/20, job names at 14/19, and body/controls at 13/18. Labels and metadata stay at 12/16 and badges at 11/14. Values are rem-based and scale with browser preferences.

Use 12 px card padding, 8 px section gaps and 16 px major gaps. Header, sheets, inspector and notification rows use the same compact rhythm. Keep text-entry fields at least 16 px and interactive targets at least 44 px. Reduce visible chrome and spacing rather than overlapping hit areas.

## Single mobile filter entry

The compact Queue row contains List/Board and the Queue controls icon. Status filtering, All jobs, Search and Sort live inside the sheet. Board also offers Jump to stage inside the sheet. It moves to a stage without filtering its cards. Status selection filters cards in place and reveals its Board column. Keep all five column headings and horizontal navigation. The icon indicates active filtering, search or non-default sort and exposes the current filter through its accessible label and tooltip.

## Mobile title and queue switching

Align Render queue with List/Board and Queue controls in one row. On mobile replace the full-width queue select with a 44 px icon beside Online. Its anchored menu lists full queue names with the current choice checked. Reuse existing switching behavior, accessible naming and Escape focus return. Desktop retains its select.


## Job shortcuts and mobile Board

Place the configured header shortcut immediately before the job chevron in compact and expanded cards when the action is available. Place up to four configured bottom shortcuts and the fixed Job details icon in a trailing group beneath the expanded card content. Order status filters by their Board columns. Keep names and focus tooltips available, and use the shared 44 px icon targets. Preferences apply to the current dashboard connection in this browser.

Board order is Attention, Queued, Rendering, Ready to review and Done. Keep each heading and total visible when its stage is closed. Automatically close empty stages until they receive work. Remember manual expansion choices per queue. The desktop uses narrower tracks for closed stages and stable scroll gutters in expanded columns.

On mobile, every Board column fills the scrollport with a gutter between snapped columns, including closed stages. Preserve horizontal touch navigation and reveal the selected stage after a filter change. Tapping the heading expands or collapses that stage.

Ease desktop stage widths and reveal or hide stage content using the shared motion tokens. On mobile, animate the content while keeping the snap tracks full width. With Reduce Motion, apply the new stage state immediately.


## Render controls and Settings

Group batch modes into one row of icon buttons with accessible names and tooltips. Show the selected mode beside the group, with a description at phone widths. Show the frame count only for Fixed. Keep controls at least 44 px on touch layouts and align the Pause, Resume and Copy path icons with other card actions. In Settings, show the selected shortcuts in card order alongside the saved controls.
