/** `?project=<id>` of the page, to carry the project (and its flow bar) to the next one. */
import { useLocation } from 'react-router-dom';

export function useProjectQuery(): string {
  const { search } = useLocation();
  const project = new URLSearchParams(search).get('project');
  return project ? `?project=${encodeURIComponent(project)}` : '';
}
