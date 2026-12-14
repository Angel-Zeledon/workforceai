import { Audiences } from '@/app/(home)/sections/Audiences';
import { Contact } from '@/app/(home)/sections/Contact';
import { Faq } from '@/app/(home)/sections/Faq';
import { Features } from '@/app/(home)/sections/Features';
import { Hero } from '@/app/(home)/sections/Hero';
import { Pricing } from '@/app/(home)/sections/Pricing';
import { ProductPreview } from '@/app/(home)/sections/ProductPreview';
import { ProductNotice } from '@/components/ProductNotice';
import type { Locale } from '@/lib/i18n';

export function LabsPage({ locale }: { locale: Locale }) {
  return (
    <>
      <ProductNotice locale={locale} product="labs" />
      <Hero locale={locale} />
      <ProductPreview locale={locale} />
      <Features locale={locale} />
      <Audiences locale={locale} />
      <Pricing locale={locale} />
      <Contact locale={locale} product="labs" />
      <Faq locale={locale} />
    </>
  );
}
