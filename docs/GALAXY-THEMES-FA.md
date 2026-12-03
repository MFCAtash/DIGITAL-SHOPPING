<!-- English summary added for non-Persian readers; original Persian text kept intact below. -->

> **English summary:** *Galaxy Themes* proposal for **Digital Shopping**. Status: all six galaxy themes applied (user-selectable), with **GSAP + ScrollTrigger** for background/animation; live preview `docs/galaxy-themes.html`; UI is fully bilingual **fa/en**; brand is Digital Shopping (old brand intro removed).
>
> **1. Themes** (dark galaxy palettes; name / background / halo-1 / halo-2 / accent / mood):
> - Nebula Violet `#0B0716` `#7C3AED`/`#EC4899` `#A78BFA` — cinematic, luxury, violet-pink
> - Aurora Mint `#04140F` `#10B981`/`#22D3EE` `#6EE7B7` — green-cyan aurora, futuristic
> - Solar Gold `#140D05` `#F59E0B`/`#FDE68A` `#FBBF24` — warm gold, campaign-friendly
> - Ocean Blue `#020B1A` `#2563EB`/`#38BDF8` `#60A5FA` — oceanic blue, trustworthy
> - Rose Nebula `#160611` `#DB2777`/`#F472B6` `#F9A8D4` — bold, youthful
> - Cosmic Silver `#0B0D12` `#64748B`/`#E2E8F0` `#CBD5E1` — minimal silver, high contrast
>
> **2. Animation & background libraries** (recommended): **Motion (Framer Motion)** (`motion`, recommended, React-native, lightweight) for menu/theme-transition/content-entrance; **GSAP + ScrollTrigger** (`gsap`) for cinematic scroll-based parallax; **CSS-only** (no dependency, radial-gradient + blur halos/stars like the preview). Current preview is fully **CSS-only**; the chosen library is wired in after theme selection.
>
> **3. Notes:** galaxy styling intentionally departs from old ADR-002 (no blur/gradient) as a separate **campaign skin**; previous warm-paper / velvet-night themes remain intact. Smart dropdown closes on Escape / outside click and respects RTL. Theme switcher stays on top; selecting a theme cycles through all skins. Honor `prefers-reduced-motion`. Original Persian text kept intact below.
>
> ---

# تمهای کهکشانی پیشنهادی — Digital Shopping

> وضعیت: **تمام شش تم اعمال شد** (انتخاب کاربر) همراه با **GSAP + ScrollTrigger** برای زمینه و انیمیشن.
> پیشنمایش زنده: `docs/galaxy-themes.html`. برند **Digital Shopping** است و بخش قدیمی معرفی برند حذف شد.
> زبان رابط کاملاً دوزبانه fa/en است.

## ۱٫ تمها

| تم | زمینه | هالهٔ ۱ / هالهٔ ۲ | اکسن | حس |
|---|---|---|---|---|
| Nebula Violet | `#0B0716` | `#7C3AED` / `#EC4899` | `#A78BFA` | سینمایی، لوکس، بنفش-صورتی |
| Aurora Mint | `#04140F` | `#10B981` / `#22D3EE` | `#6EE7B7` | آرورای سبز-فیروزهای، آیندهگرا |
| Solar Gold | `#140D05` | `#F59E0B` / `#FDE68A` | `#FBBF24` | طلایی گرم، مناسب کمپین |
| Ocean Blue | `#020B1A` | `#2563EB` / `#38BDF8` | `#60A5FA` | آبی اقیانوسی، قابل اعتماد |
| Rose Nebula | `#160611` | `#DB2777` / `#F472B6` | `#F9A8D4` | جسور و جوانانه |
| Cosmic Silver | `#0B0D12` | `#64748B` / `#E2E8F0` | `#CBD5E1` | مینیمال نقرهای با کنتراست بالا |

## ۲٫ تکنولوژی و کتابخانهٔ پیشنهادی برای انیمیشن و زمینه

| گزینه | کتابخانه | کاربرد |
|---|---|---|
| **Motion (Framer Motion)** — توصیه | `motion` | انیمیشن منو، انتقال تمها و ورود محتوا، کاملاً React-native و سبک |
| GSAP + ScrollTrigger | `gsap` | حرکتهای سینمایی و scroll-based parallax برای تم کهکشانی |
| CSS-only | بدون وابستگی | هالهها و ستارها با `radial-gradient` + `blur` (همانند پیشنمایش) |

> پیشنمایش فعلی **کاملاً CSS-only** است تا بدون نصب پکیج قابل مشاهده باشد.
> پس از انتخاب تم، کتابخانهٔ انتخابشده را اضافه و انیمیشنها را به کامپوننتها متصل میکنیم.

## ۳٫ نکات مهم

- تمهای کهکشانی عمداً از قواعد قدیمی ADR-002 (بدون blur/gradient) عدول میکنند؛
  این یک **پوستهٔ کمپین** جداگانه است و تمهای قبلی کاغذ گرم/شب مخملی دستنخورده میمانند.
- منوی کشویی هوشمند با Escape و کلیک بیرون بسته میشود و RTL را رعایت میکند.
- دکمهٔ تغییر تم در بالای صفحه باقی میماند و در صورت انتخاب تمها، چرخش میان تمام پوستهها میکند.
