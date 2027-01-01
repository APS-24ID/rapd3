/** The files a page has of a result, wherever it reads them from: the result, or a share. */
export interface ResultFiles {
  files: { name: string; role: string; label?: string | null }[];
  href(name: string): string;
  text(name: string): Promise<string>;
}
