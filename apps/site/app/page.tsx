/**
 * Landing page — pycaret.org/.
 *
 * Presents PyCaret Studio (the visual ML platform). Each section is a small
 * Server Component under `app/(home)/sections/`; only the hero background
 * canvas is a client component.
 */
import { Faq } from './(home)/sections/Faq';
import { Features } from './(home)/sections/Features';
import { FinalCta } from './(home)/sections/FinalCta';
import { ForDevelopers } from './(home)/sections/ForDevelopers';
import { Hero } from './(home)/sections/Hero';
import { HowItWorks } from './(home)/sections/HowItWorks';
import { ProductPreview } from './(home)/sections/ProductPreview';

export default function HomePage() {
  return (
    <>
      <Hero />
      <ProductPreview />
      <HowItWorks />
      <Features />
      <ForDevelopers />
      <Faq />
      <FinalCta />
    </>
  );
}
