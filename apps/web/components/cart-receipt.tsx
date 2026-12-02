"use client";

import { Button, formatJalali, formatToman, toFaDigits, type FormatLocale } from "@digital-shopping/ui";
import type { ReceiptDto } from "@/lib/types";
import { useT } from "./locale-provider";

interface ReceiptTemplateProps {
  receipt: ReceiptDto;
  locale: FormatLocale;
}

/** قالب چاپی رسید سبد خرید: سربرگ، جدول اقلام، جمع‌بندی و توضیحات پایانی. */
export function ReceiptTemplate({ receipt, locale }: ReceiptTemplateProps) {
  const { t } = useT();
  const money = (n: number | null | undefined) => formatToman(n, {}, locale);
  const dateStr = formatJalali(receipt.created_at, "long", "Asia/Tehran", locale);
  const rows = receipt.items.map((item, index) => ({ ...item, num: index + 1 }));

  return (
    <article className="receipt-paper" id="receipt-paper">
      <header className="receipt-paper__head">
        <p className="receipt-paper__store">{receipt.store_name}</p>
        <h3 className="receipt-paper__title">{t("cart.receiptTitle")}</h3>
        <div className="receipt-paper__meta">
          <span>#{receipt.id}</span>
          <span>{dateStr}</span>
        </div>
      </header>

      <table className="receipt-paper__table">
        <thead>
          <tr>
            <th className="cx-num">#</th>
            <th>{t("cart.items")}</th>
            <th className="cx-num">{t("cart.qty")}</th>
            <th className="cx-num">{t("cart.each")}</th>
            <th className="cx-num">{t("cart.lineTotal")}</th>
          </tr>
        </thead>
        <tbody>
          {rows.map((r) => (
            <tr key={r.slug}>
              <td className="cx-num">{toFaDigits(r.num, locale)}</td>
              <td>
                {r.name}
                {r.brand ? ` — ${r.brand}` : ""}
              </td>
              <td className="cx-num">{toFaDigits(r.qty, locale)}</td>
              <td className="cx-num">{money(r.unit_toman)}</td>
              <td className="cx-num">{money(r.line_toman)}</td>
            </tr>
          ))}
        </tbody>
      </table>

      <dl className="receipt-paper__totals">
        <div>
          <dt>{t("cart.items")}</dt>
          <dd className="cx-num">{toFaDigits(receipt.item_count, locale)}</dd>
        </div>
        <div>
          <dt>{t("cart.qty")}</dt>
          <dd className="cx-num">{toFaDigits(receipt.total_qty, locale)}</dd>
        </div>
        <div>
          <dt>{t("cart.subtotal")}</dt>
          <dd className="cx-num">{money(receipt.subtotal_toman)}</dd>
        </div>
        {receipt.discount_toman > 0 ? (
          <div>
            <dt>{t("checkout.discount")}</dt>
            <dd className="cx-num">− {money(receipt.discount_toman)}</dd>
          </div>
        ) : null}
        <div className="receipt-paper__final">
          <dt>{t("cart.total")}</dt>
          <dd className="cx-num">{money(receipt.final_toman)}</dd>
        </div>
      </dl>

      <footer className="receipt-paper__foot">
        <p>{t("cart.receiptThankYou")}</p>
        <p className="receipt-paper__note">{t("cart.receiptNote")}</p>
      </footer>
    </article>
  );
}

interface CartReceiptProps {
  receipt: ReceiptDto;
  locale: FormatLocale;
  onClose: () => void;
}

/** پیش‌نمایش رسید + اقدام چاپ (window.print). */
export function CartReceipt({ receipt, locale, onClose }: CartReceiptProps) {
  const { t } = useT();
  return (
    <section className="panel receipt-preview" aria-label={t("cart.receiptTitle")}>
      <div className="receipt-preview__head">
        <h2 className="section__title" style={{ fontSize: "var(--cx-text-xl)", marginBlockStart: 0 }}>
          {t("cart.receiptTitle")}
        </h2>
        <Button variant="ghost" size="sm" onClick={onClose}>
          {t("common.close")}
        </Button>
      </div>
      <ReceiptTemplate receipt={receipt} locale={locale} />
      <div className="receipt-preview__actions">
        <Button variant="primary" onClick={() => window.print()}>
          {t("cart.printReceipt")}
        </Button>
      </div>
    </section>
  );
}
