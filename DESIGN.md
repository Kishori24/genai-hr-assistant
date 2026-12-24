# Orgix | Workspace design

## Direction
Use the precision of an operations console with the warmth of a people team. A deep evergreen rail anchors the workspace. A warm canvas, fine borders and compact type make large amounts of information easy to scan. Keep the copper orbit as the brand signature.

## Reference notes
- Primary reference [Linear in the VoltAgent DESIGN.md collection](https://github.com/VoltAgent/awesome-design-md) and [Linear's interface redesign](https://linear.app/now/how-we-redesigned-the-linear-ui). Align icons, labels and controls to a consistent baseline. Reduce competing surfaces.
- [Google Labs DESIGN.md](https://github.com/google-labs-code/design.md) informs how we document visual decisions. [Vercel Geist](https://vercel.com/geist/colors) informs the separation of text, interaction and surface colors.
- [Notion](https://www.notion.com/product) informs quiet document reading. [Rippling](https://www.rippling.com/platform) informs grouping people workflows around an organization.
- References are conceptual only. No third-party brand assets, templates or design files were imported. Retain license notices for existing fonts and Lucide icons.

## Tokens
Use semantic variables in web/src/studio.css. The existing blue variable is an alias for the accent, preserving older module styles.

|Purpose|Day|Night|
|---|---|---|
|Canvas|#F4F5EF|#101A18|
|Paper|#FFFFFF|#192824|
|Text|#182D29|#EEF6F1|
|Secondary|#516761|#B1C5BC|
|Rule|#D9E2DC|#334941|
|Accent|#086451|#85E1BD|
|Action with white text|#096551|#16755F|
|Selection|#E4F2EB|#233E36|
|Copper|#A05227|#FFBD87|
|Iris|#735591|#D4BAF1|

Keep navigation #102F29 with a #FFC185 selection edge. Do not use copper as a proxy for applicant quality or urgency. Pair every status with text.

## Layout and type
Use Inter Variable for the workspace, tabular numerals for data, and the existing serif italic only in the sign-in headline. Body 14px with 1.55 line height. Supporting labels 12–13px. Section headings 17px and page headings 24–32px. Use a 4px base with 8, 12, 16 and 24px group spacing. Controls use 8px corners, panels 12–14px. Use shadows for overlays and very lightly on raised surfaces.

## Interaction and content
- Keep the active organization and role visible in navigation. Preserve named icons, keyboard focus and role-based navigation. On narrow screens use the existing drawer and bottom navigation.
- Show related metrics together, with units and a dash for unknown values. Stage distribution uses the sum of stage counts. Label both percentages and counts. Department bars compare with peak headcount. Never invent trends. Offer a clear way to reset filters.
- Keep evidence and interview notes near their review controls. Keep employment decisions human. Status pills must remain legible without color. Preserve horizontal scrolling inside dense tables.
- Chat uses right-aligned tinted user messages and neutral assistant responses. Keep the composer anchored on phones. Never animate each token. Keep conversation history and authorized actions explicit.
- Use 160–190ms transitions, visible focus and reduced-motion overrides. Distinguish empty, filtered, loading and error states. Keep form labels visible. Use 16px inputs on phones.
- Check 390px, 820px and desktop widths. Aim for WCAG AA text contrast. Verify content-heavy and empty states without changing authorization, data or API contracts.

## Workspace entrance
The [reference site](https://orgixapp.com/) informed the dark hero and strong type contrast. Orgix uses its own orbit motif, evergreen #092720 background, mint #A4EDCC emphasis and a warm white sign-in surface. Use the showcase for descriptive workflow steps only. Keep public content independent of private records. Below 811px the sign-in form comes first.

## Signed-in workspace
Use web/src/workbench.css for workspace-specific layout and studio.css for shared tokens. The rail and profile repeat the deep evergreen and orbit motif from the entrance. On desktop, a collapsible rail and path identify the current module. Keep navigation scoped to the existing role. On phones, retain the drawer and bottom navigation. Dashboard totals share one surface, with priority metrics above supporting counts. The application ring shows proportions, with selectable labels giving counts and percentages. Never inject placeholders as data. AI suggestions use named buttons with leading icons. Busy responses have a quiet edge indicator. Keep all controls keyboard accessible.
