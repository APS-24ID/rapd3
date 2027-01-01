/**
 * The programs behind the pipelines, by the names people know them by. This is the only
 * place that has them: a pipeline not here is shown by its own name.
 */
const PROGRAMS: Record<string, string> = {
  'mxi-reduce': 'mxi',
  'mxi-characterise': 'Snapshot',
  'rapd-integrate': 'XDS',
  dials: 'DIALS',
  xia2: 'xia2',
  autoproc: 'autoPROC',
  'dimple-refine': 'DIMPLE',
  'dimple-pictures': 'DIMPLE’s pictures',
  'sherd-place': 'sherd',
  'find-structure': 'Known structure',
};

export function programName(pipeline: string): string {
  return PROGRAMS[pipeline] ?? pipeline;
}

/** The pipeline's own name, to stand beside its program's; nothing where they are the same. */
export function besideName(pipeline: string): string {
  return programName(pipeline).toLowerCase() === pipeline.toLowerCase() ? '' : pipeline;
}
