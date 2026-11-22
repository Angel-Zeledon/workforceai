/**
 * Landing page: mlflow.es/. Each section is a small Server Component
 * under `app/(home)/sections/`; only the hero canvas is a client component.
 */
import { Contact } from './(home)/sections/Contact';
import { Faq } from './(home)/sections/Faq';
import { Features } from './(home)/sections/Features';
import { Hero } from './(home)/sections/Hero';
import { Pricing } from './(home)/sections/Pricing';
import { ProductPreview } from './(home)/sections/ProductPreview';

export const metadata = { alternates: { canonical: '/' } };

export default function HomePage() {
  return (
    <>
      <Hero />
      <ProductPreview />
      <Features />
      <Pricing />
      <Contact />
      <Faq />
    </>
  );
}
