import type {
  BeamSession,
  DatasetPage,
  Group,
  HubClient,
  HubEvent,
  Infrastructure,
  Me,
  Processing,
  ProcessingPage,
  Project,
  ProjectFile,
  Queue,
  Read,
  ResultContext,
  ResultDocument,
  Sample,
  Status,
} from '../app/api/client';
import type { EventStream, Live, StreamOptions } from '../app/live/stream';

/** A hub that answers from what the test gives it. */
export class FakeHub implements HubClient {
  pages = new Map<string, Read<DatasetPage>>();
  reads: Read<Processing>[] = [];
  past: HubEvent[] = [];
  asked: string[] = [];
  failWith?: Error;

  /** A sample's datasets of a kind, by `${sample_id}/${kind}`. */
  sampleDatasets = new Map<string, Read<DatasetPage>>();

  async datasets(query: { before?: string; sample_id?: string; kind?: string } = {}) {
    if (query.sample_id) {
      this.asked.push(`datasets sample=${query.sample_id} kind=${query.kind}`);
      const found = this.sampleDatasets.get(`${query.sample_id}/${query.kind}`);
      if (!found) throw new Error(`no datasets of sample ${query.sample_id}`);
      return found;
    }
    this.asked.push(`datasets before=${query.before ?? ''}`);
    if (this.failWith) throw this.failWith;
    const page = this.pages.get(query.before ?? '');
    if (!page) throw new Error(`no page before ${query.before}`);
    return page;
  }

  async processing(id: string) {
    this.asked.push(`processing ${id}`);
    if (this.failWith) throw this.failWith;
    const read = this.reads.length > 1 ? this.reads.shift() : this.reads[0];
    if (!read) throw new Error('no read');
    return read;
  }

  /** Pages of datasets with their processing, by `before`. */
  rows = new Map<string, Read<ProcessingPage>>();
  statusIs?: Read<Status>;
  queueIs?: Read<Queue>;

  async processingPage(
    query: { before?: string; beamline?: string; session_id?: string; project_id?: string } = {},
  ) {
    const of = query.session_id ?? query.project_id;
    this.asked.push(
      of
        ? `page before=${query.before ?? ''} of=${of}`
        : `page before=${query.before ?? ''} beamline=${query.beamline ?? ''}`,
    );
    if (this.failWith) throw this.failWith;
    const page = this.rows.get(query.before ?? '');
    if (!page) throw new Error(`no page before ${query.before}`);
    return page;
  }

  async status() {
    this.asked.push('status');
    if (this.failWith) throw this.failWith;
    if (!this.statusIs) throw new Error('no status');
    return this.statusIs;
  }

  async queue() {
    this.asked.push('queue');
    if (this.failWith) throw this.failWith;
    if (!this.queueIs) throw new Error('no queue');
    return this.queueIs;
  }

  async datasetEvents(id: string) {
    this.asked.push(`events ${id}`);
    return this.past;
  }

  /** Records of people and samples, newest first. */
  groupsAre: Group[] = [];
  sessionsAre: BeamSession[] = [];
  projectsAre: Project[] = [];
  samplesAre: Sample[] = [];
  /** The event seq their reads were made at. */
  recordsSeq = 1;

  private one<T>(kind: string, id: string, all: T[], idOf: (r: T) => string): Read<T> {
    this.asked.push(`${kind} ${id}`);
    if (this.failWith) throw this.failWith;
    const data = all.find((r) => idOf(r) === id);
    if (!data) throw new Error(`404: no ${kind} ${id}`);
    return { data, seq: this.recordsSeq };
  }

  async group(id: string) {
    return this.one('group', id, this.groupsAre, (r) => r.group_id);
  }

  async session(id: string) {
    return this.one('session', id, this.sessionsAre, (r) => r.session_id);
  }

  async project(id: string) {
    return this.one('project', id, this.projectsAre, (r) => r.project_id);
  }

  async sessions(query: { group_id?: string; before?: string } = {}) {
    this.asked.push(`sessions group=${query.group_id ?? ''} before=${query.before ?? ''}`);
    if (this.failWith) throw this.failWith;
    const sessions = this.sessionsAre.filter((r) => !query.group_id || r.group_id === query.group_id);
    return { data: { sessions, next: this.nextIs }, seq: this.recordsSeq };
  }

  async projects(query: { group_id?: string; before?: string } = {}) {
    this.asked.push(`projects group=${query.group_id ?? ''} before=${query.before ?? ''}`);
    if (this.failWith) throw this.failWith;
    const projects = this.projectsAre.filter((r) => !query.group_id || r.group_id === query.group_id);
    return { data: { projects, next: this.nextIs }, seq: this.recordsSeq };
  }

  filesAre: ProjectFile[] = [];

  async projectFiles(id: string) {
    this.asked.push(`files ${id}`);
    return { data: this.filesAre, seq: this.recordsSeq };
  }

  async samples(query: { project_id?: string; session_id?: string } = {}) {
    this.asked.push(`samples of=${query.project_id ?? query.session_id ?? ''}`);
    if (this.failWith) throw this.failWith;
    const samples = this.samplesAre.filter(
      (r) =>
        (!query.project_id || r.project_id === query.project_id) &&
        (!query.session_id || r.session_ids.includes(query.session_id)),
    );
    return { data: { samples, next: null }, seq: this.recordsSeq };
  }

  /** The `next` a list of sessions, projects or samples gives. */
  nextIs: string | null = null;

  /** What runs where, if the test asks. */
  places?: Infrastructure;

  async infrastructure() {
    this.asked.push('infrastructure');
    if (this.failWith) throw this.failWith;
    if (!this.places) throw new Error('no infrastructure');
    return this.places;
  }

  /** What `/me` says: by default, a hub without sign-in. */
  meIs: Me | Error = { sign_in: false, view_as: false, person: null };

  async me() {
    this.asked.push('me');
    if (this.meIs instanceof Error) throw this.meIs;
    return this.meIs;
  }

  async signOut() {
    this.asked.push('sign out');
    this.meIs = { sign_in: true, view_as: false, person: null };
  }

  results = new Map<string, { document: ResultDocument; context: ResultContext }>();
  texts = new Map<string, string>();

  async result(id: string) {
    this.asked.push(`result ${id}`);
    if (this.failWith) throw this.failWith;
    const got = this.results.get(id);
    if (!got) throw new Error(`404: no result ${id}`);
    return got.document;
  }

  async resultContext(id: string) {
    this.asked.push(`context ${id}`);
    if (this.failWith) throw this.failWith;
    const got = this.results.get(id);
    if (!got) throw new Error(`404: no result ${id}`);
    return got.context;
  }

  async resultText(id: string, name: string) {
    this.asked.push(`text ${id} ${name}`);
    const text = this.texts.get(name);
    if (text === undefined) throw new Error(`404: no file ${name}`);
    return text;
  }
}

/** Streams the page opened, to send events on as the hub would. */
export class FakeStreams {
  opened: (StreamOptions & { closed: boolean })[] = [];

  readonly open = (options: StreamOptions): EventStream => {
    const record = { ...options, closed: false };
    this.opened.push(record);
    return { close: () => (record.closed = true), lastSeq: options.after } as unknown as EventStream;
  };

  get last() {
    const s = this.opened.at(-1);
    if (!s) throw new Error('no stream opened');
    return s;
  }

  send(event: HubEvent) {
    this.last.onEvent(event);
  }

  live(live: Live) {
    this.last.onLive?.(live);
  }
}
