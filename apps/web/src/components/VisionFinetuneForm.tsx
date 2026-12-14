/** Fine-tune an image classifier or detector on a compute agent (Settings > Metrics > image models): the wizard. */

import { VisionFinetuneWizard } from '@/components/visionft/VisionFinetuneWizard';

export function VisionFinetuneForm({ wsId }: { wsId: string }) {
  return <VisionFinetuneWizard wsId={wsId} />;
}
