---
name: Universal Messaging Framework
colors:
  surface: '#fcf9f8'
  surface-dim: '#dcd9d9'
  surface-bright: '#fcf9f8'
  surface-container-lowest: '#ffffff'
  surface-container-low: '#f6f3f2'
  surface-container: '#f0eded'
  surface-container-high: '#eae7e7'
  surface-container-highest: '#e5e2e1'
  on-surface: '#1c1b1b'
  on-surface-variant: '#3d4a3d'
  inverse-surface: '#313030'
  inverse-on-surface: '#f3f0ef'
  outline: '#6c7b6c'
  outline-variant: '#bbcbba'
  surface-tint: '#006d33'
  primary: '#006d33'
  on-primary: '#ffffff'
  primary-container: '#07c160'
  on-primary-container: '#00471f'
  inverse-primary: '#45e17c'
  secondary: '#006495'
  on-secondary: '#ffffff'
  secondary-container: '#05acfd'
  on-secondary-container: '#003d5d'
  tertiary: '#a23d33'
  on-tertiary: '#ffffff'
  tertiary-container: '#ff8475'
  on-tertiary-container: '#741c16'
  error: '#ba1a1a'
  on-error: '#ffffff'
  error-container: '#ffdad6'
  on-error-container: '#93000a'
  primary-fixed: '#66ff95'
  primary-fixed-dim: '#45e17c'
  on-primary-fixed: '#00210b'
  on-primary-fixed-variant: '#005225'
  secondary-fixed: '#cbe6ff'
  secondary-fixed-dim: '#90cdff'
  on-secondary-fixed: '#001e31'
  on-secondary-fixed-variant: '#004b72'
  tertiary-fixed: '#ffdad5'
  tertiary-fixed-dim: '#ffb4aa'
  on-tertiary-fixed: '#410001'
  on-tertiary-fixed-variant: '#82261e'
  background: '#fcf9f8'
  on-background: '#1c1b1b'
  surface-variant: '#e5e2e1'
typography:
  headline-xl:
    fontFamily: Inter
    fontSize: 32px
    fontWeight: '600'
    lineHeight: 40px
    letterSpacing: -0.02em
  headline-lg:
    fontFamily: Inter
    fontSize: 24px
    fontWeight: '600'
    lineHeight: 32px
    letterSpacing: -0.01em
  headline-md:
    fontFamily: Inter
    fontSize: 20px
    fontWeight: '600'
    lineHeight: 28px
  body-lg:
    fontFamily: Inter
    fontSize: 17px
    fontWeight: '400'
    lineHeight: 24px
  body-md:
    fontFamily: Inter
    fontSize: 15px
    fontWeight: '400'
    lineHeight: 22px
  label-md:
    fontFamily: Inter
    fontSize: 13px
    fontWeight: '500'
    lineHeight: 18px
    letterSpacing: 0.01em
  label-sm:
    fontFamily: Inter
    fontSize: 11px
    fontWeight: '500'
    lineHeight: 16px
    letterSpacing: 0.02em
  headline-xl-mobile:
    fontFamily: Inter
    fontSize: 28px
    fontWeight: '600'
    lineHeight: 36px
rounded:
  sm: 0.25rem
  DEFAULT: 0.5rem
  md: 0.75rem
  lg: 1rem
  xl: 1.5rem
  full: 9999px
spacing:
  base: 4px
  xs: 4px
  sm: 8px
  md: 16px
  lg: 24px
  xl: 32px
  gutter: 12px
  margin-mobile: 16px
  margin-desktop: 40px
---

## Brand & Style

This design system is built on the principles of hyper-efficiency, accessibility, and utilitarian minimalism. It is designed to facilitate high-frequency communication and task management without cognitive overload. The personality is "Quietly Capable"—it remains invisible until needed, prioritizing content clarity over decorative elements.

The aesthetic follows a **Modern/Minimalist** movement. It relies on a restrained palette, generous white space, and a clear information hierarchy. By avoiding gradients, complex shadows, or trendy textures, the design system ensures long-term visual durability and consistent performance across diverse device ecosystems.

## Colors

The color strategy is dominated by the signature Green (#07C160), used intentionally for primary actions, success states, and brand presence. 

- **Primary:** The core brand green is used for the most important interactive elements.
- **Secondary:** A functional blue is introduced for links and secondary informational cues to distinguish them from brand-specific actions.
- **Surface Strategy:** In light mode, we use an extremely light gray (#F7F7F7) for backgrounds to provide a subtle contrast against pure white cards and input fields. In dark mode, the system shifts to a deep charcoal (#111111) to reduce eye strain while maintaining legibility with off-white text.
- **Neutral:** A spectrum of grays is used for text hierarchy, with #191919 serving as the primary "near-black" for text in light mode.

## Typography

The typography system uses **Inter** for its exceptional legibility and neutral, professional character. It is optimized for both short-form messaging and dense information displays.

The type scale is built on a 17pt base (body-lg), which is the standard for high-readability mobile interfaces. Weight is used sparingly to denote hierarchy: Semibold (600) for headers and Medium (500) for labels. Line heights are kept tight to maximize content density without sacrificing readability. For Chinese characters (via Noto Sans SC fallback), the same weight and scale principles apply to maintain a unified visual weight.

## Layout & Spacing

The design system utilizes a **Fluid Grid** model with a focus on vertical rhythm. 

- **Grid:** A 12-column grid is used for desktop, while a single-column stack is standard for mobile. 
- **Margins:** A strict 16px margin is maintained on mobile devices to ensure content doesn't bleed to the edges.
- **Rhythm:** All spacing (padding, margins, gaps) must be a multiple of the 4px base unit. 
- **Density:** High-density layouts are preferred. List items and chat bubbles should use 'md' (16px) horizontal padding and 'sm' (8px) vertical padding to pack information efficiently.

## Elevation & Depth

This system avoids heavy drop shadows, favoring **Tonal Layers** and **Low-Contrast Outlines** to define depth.

- **Level 0 (Background):** Used for the main canvas (#F7F7F7 light / #111111 dark).
- **Level 1 (Surface):** Default container color (#FFFFFF light / #191919 dark). No shadow.
- **Level 2 (Overlays/Popovers):** Used for menus and modals. These use a very subtle, large-radius shadow: `0 4px 24px rgba(0,0,0,0.08)`. 
- **Separators:** 1px solid lines (#EDEDED light / #2C2C2C dark) are the primary tool for distinguishing between list items and sections, rather than elevation.

## Shapes

The shape language is consistently **Rounded (8px)**. This radius is applied to buttons, input fields, and cards. 

- **Standard Radius:** 8px (0.5rem) for almost all UI components to evoke a friendly but structured feel.
- **Large Radius:** 16px (1rem) for larger containers like modals or bottom sheets.
- **Circular:** Reserved exclusively for user avatars to differentiate people from interactive UI components.

## Components

### Buttons
- **Primary:** Solid #07C160 background with white text. No border.
- **Secondary:** Light gray background (#F2F2F2) with #07C160 text for a softer call to action.
- **Ghost:** Transparent background with neutral text, used for less frequent actions.

### Inputs
- **Field:** Solid white background in light mode, 8px radius. 
- **Border:** Use a subtle 1px border only on focus (Primary Green). Otherwise, use a light gray stroke.
- **Labels:** Use `label-md` placed directly above the field or inline for compact forms.

### Chat Bubbles & Cards
- **Sent Bubbles:** Primary Green background with white text, aligned right.
- **Received Bubbles:** Pure white (light mode) or #191919 (dark mode), aligned left.
- **Cards:** White background with 8px radius. Use a 1px border (#EDEDED) instead of a shadow for definition.

### Lists
- Standardized 56px height for single-line items.
- 16px horizontal padding.
- 1px hairline separator, inset by 16px to align with text.

### Chips
- Small, 4px rounded corners.
- Background #F2F2F2 with `label-sm` typography. Used for tags, filters, or status indicators.