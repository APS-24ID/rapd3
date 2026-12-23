import {
  ChangeDetectionStrategy,
  Component,
  computed,
  inject,
  input,
  output,
  signal,
} from '@angular/core';

import type { ProjectFile } from '../api/client';
import { HUB } from '../hub';

/** Adds a file to a project: the model DIMPLE places, a free set to keep, or another. */
@Component({
  selector: 'r-add-file',
  changeDetection: ChangeDetectionStrategy.OnPush,
  template: `
    <h3>Add a file</h3>
    <div class="row">
      <select #kind class="in" aria-label="What the file is" (change)="kindIs.set(kind.value)">
        @for (k of kinds; track k[0]) { <option [value]="k[0]">{{ k[1] }}</option> }
      </select>
      @if (kindIs() === 'free_set' && models().length) {
        <select #model class="in" aria-label="The model it goes with" (change)="goesWith.set(model.value)">
          <option value="">for any model</option>
          @for (m of models(); track m) { <option [value]="m">for {{ m }}</option> }
        </select>
      }
      <input #file type="file" class="in" aria-label="File" (change)="chosen.set(file.files?.[0] ?? null)" />
      <button type="button" class="btn" [disabled]="!chosen() || sending()" (click)="add(file)">
        {{ sending() ? 'Adding…' : 'Add' }}
      </button>
    </div>
    @if (error(); as e) { <p class="bad" role="alert">Not added: {{ e }}</p> }
  `,
  styles: `
    .row { display: flex; flex-wrap: wrap; gap: 8px; align-items: center; }
  `,
})
export class AddFile {
  readonly project = input.required<string>();
  readonly files = input.required<ProjectFile[]>();
  readonly added = output<void>();

  private readonly hub = inject(HUB);
  protected readonly kinds = [
    ['model', 'Model'],
    ['free_set', 'Free set'],
    ['sequence', 'Sequence'],
    ['other', 'Other'],
  ];
  protected readonly kindIs = signal('model');
  protected readonly goesWith = signal('');
  protected readonly chosen = signal<File | null>(null);
  protected readonly sending = signal(false);
  protected readonly error = signal<string | null>(null);
  protected readonly models = computed(() =>
    this.files().filter((f) => f.kind === 'model').map((f) => f.name),
  );

  protected async add(chooser: HTMLInputElement): Promise<void> {
    const file = this.chosen();
    if (!file || this.sending()) return;
    this.sending.set(true);
    this.error.set(null);
    const goesWith = this.kindIs() === 'free_set' ? this.goesWith() : '';
    try {
      await this.hub.addProjectFile(this.project(), file, this.kindIs(), goesWith || undefined);
      chooser.value = '';
      this.chosen.set(null);
      this.added.emit();
    } catch (e) {
      this.error.set(e instanceof Error ? e.message : String(e));
    } finally {
      this.sending.set(false);
    }
  }
}
