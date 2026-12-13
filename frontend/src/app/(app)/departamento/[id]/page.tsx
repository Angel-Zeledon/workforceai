import { DepartmentHome } from "@/components/department-home/DepartmentHome";

/** One department of a leader of several branches, or a subdepartment. */
export default async function Page({ params }: { params: Promise<{ id: string }> }) {
  const { id } = await params;
  return <DepartmentHome id={id} />;
}
