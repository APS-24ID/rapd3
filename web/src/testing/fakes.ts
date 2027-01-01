import { HubError } from '../app/api/client';
import type {
  Asked,
  BeamSession,
  DatasetPage,
  Draft,
  Fields,
  Group,
  HubClient,
  HubEvent,
  InGroup,
  Infrastructure,
  Me,
  Member,
  NewMember,
  Now,
  PeopleQuery,
  Picture,
  Plan,
  Processing,
  ProcessingPage,
  Project,
  ProjectFile,
  Queue,
  Read,
  ResultContext,
  ResultDocument,
  ResultSummary,
  NewShare,
  Sample,
  SaveDraft,
  Saved,
  Share,
  SharedResult,
  Status,
  Timeline,
  Upload,
  User,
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

  /** A session's timeline; one of no crystals unless given. */
  timelineIs?: Timeline;
  picturesAre: Picture[] = [];

  async timeline(id: string, most?: number) {
    this.asked.push(`timeline ${id} most=${most ?? ''}`);
    if (this.failWith) throw this.failWith;
    return { data: this.timelineIs ?? { session_id: id, crystals: [] }, seq: this.recordsSeq };
  }

  async datasetPictures() {
    return this.picturesAre;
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

  usersAre: User[] = [];
  membersAre: Member[] = [];
  inGroups: InGroup[] = [];
  requestsAre: Asked[] = [];
  /** What was changed of people and groups, in order; and what the hub gives or throws. */
  did: string[] = [];
  answers: (Asked[] | Error)[] = [];

  private async does(what: string): Promise<Asked[]> {
    this.did.push(what);
    const answer = this.answers.shift() ?? [];
    if (answer instanceof Error) throw answer;
    return answer;
  }

  async users(query: PeopleQuery = {}) {
    this.asked.push(`users search=${query.search ?? ''} retired=${!!query.include_retired}`);
    return { data: { users: this.usersAre, next: this.nextIs }, seq: this.recordsSeq };
  }

  async user(id: string) {
    return this.one('user', id, this.usersAre, (r) => r.user_id);
  }

  async groupsOf() {
    return { data: this.inGroups, seq: this.recordsSeq };
  }

  async members(id: string) {
    this.asked.push(`members ${id}`);
    return { data: this.membersAre, seq: this.recordsSeq };
  }

  addMember(group: string, who: NewMember) {
    return this.does(`add ${group} ${who.email} ${who.user_name ?? '-'} ${who.roles.join('+')}`);
  }

  setRoles(group: string, user: string, roles: string[]) {
    return this.does(`roles ${group} ${user} ${roles.join('+')}`);
  }

  removeMember(group: string, user: string) {
    return this.does(`remove ${group} ${user}`);
  }

  async makeUser(values: Fields) {
    return { waiting: await this.does(`make user ${JSON.stringify(values)}`), id: 'new' };
  }

  async makeGroup(values: Fields) {
    return { waiting: await this.does(`make group ${JSON.stringify(values)}`), id: 'new' };
  }

  editUser(id: string, changes: Fields) {
    return this.does(`edit user ${id} ${JSON.stringify(changes)}`);
  }

  editGroup(id: string, changes: Fields) {
    return this.does(`edit group ${id} ${JSON.stringify(changes)}`);
  }

  retire(kind: string, id: string) {
    return this.does(`retire ${kind} ${id}`);
  }

  restore(kind: string, id: string) {
    return this.does(`restore ${kind} ${id}`);
  }

  async changeRequests(of: { group_id?: string; record_id?: string }) {
    const data = this.requestsAre.filter((r) => !of.record_id || r.record_id === of.record_id);
    return { data, seq: this.recordsSeq };
  }

  async withdraw(id: string) {
    await this.does(`withdraw ${id}`);
  }

  async dismiss(id: string) {
    await this.does(`dismiss ${id}`);
  }

  async groups(query: PeopleQuery = {}) {
    this.asked.push(`groups search=${query.search ?? ''}`);
    return { data: { groups: this.groupsAre, next: this.nextIs }, seq: this.recordsSeq };
  }

  /** What `sheetNow` gives, by the pucks asked for; and the drafts and saves sent. */
  nowIs: Now = {
    draft: { taken: 'T0', group_id: 'g1', projects: [], pucks: [], columns: {}, ignored: [] },
    kept: {},
    keepers: {},
    unplaced: [],
    choices: { experiment_mode: ['manual', 'auto'], collection_type: ['Native', 'Anomalous'] },
    positions: 16,
    waiting: 0,
  };
  sheetIs?: Draft;
  checked: Draft[] = [];
  saves: SaveDraft[] = [];
  uploadsAre: Upload[] = [];
  filesAdded: string[] = [];
  /** What the hub says of a draft; by default that it has nothing to say. */
  planOf: (draft: Draft) => Partial<Plan> = () => ({});
  saveFails?: Error;
  /** How many changes a save asks of the system the records live in. */
  asksHome = 0;

  async sheetNow(id: string, pucks?: string[]) {
    this.asked.push(`now ${id} ${pucks?.join(',') ?? 'all'}`);
    const { draft } = this.nowIs;
    const held = draft.pucks.filter((p) => !pucks || pucks.includes(String(p.name)));
    const data = structuredClone({ ...this.nowIs, draft: { ...draft, pucks: held } });
    return { data, seq: this.recordsSeq };
  }

  async readSheet() {
    if (!this.sheetIs) throw new Error('422: this is not a sample sheet');
    return structuredClone(this.sheetIs);
  }

  private plan(draft: Draft): Plan {
    const none = { system: null, waiting: 0, items: [], pucks: [], problems: [], errors: 0, left_out: 0, names: {} };
    return { fingerprint: `f${this.checked.length}`, ...none, ...this.planOf(draft) };
  }

  async checkDraft(_: string, draft: Draft) {
    this.checked.push(draft);
    return this.plan(draft);
  }

  async saveDraft(_: string, save: SaveDraft): Promise<Saved> {
    if (this.saveFails) throw this.saveFails;
    this.saves.push(save);
    return { plan: this.plan(save.draft), asked: this.asksHome, upload_id: null };
  }

  async sheetUploads() {
    return this.uploadsAre;
  }

  async addProjectFile(project: string, file: File, kind: string, goesWith?: string) {
    this.filesAdded.push([project, file.name, kind, goesWith ?? ''].join(' ').trim());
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
  meIs: (Omit<Me, 'sharing'> & { sharing?: boolean }) | Error = { sign_in: false, view_as: false, person: null };

  async me() {
    this.asked.push('me');
    if (this.meIs instanceof Error) throw this.meIs;
    return { sharing: false, ...this.meIs };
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

  /** What the cards read, by the result's id. */
  summaries = new Map<string, ResultSummary>();

  async resultSummary(id: string) {
    this.asked.push(`summary ${id}`);
    const got = this.summaries.get(id);
    if (!got) throw new Error(`404: no result ${id}`);
    return got;
  }

  async resultText(id: string, name: string) {
    this.asked.push(`text ${id} ${name}`);
    const text = this.texts.get(name);
    if (text === undefined) throw new Error(`404: no file ${name}`);
    return text;
  }

  /** The links to a result; and what an opened one shows, by its token. */
  sharesAre: Share[] = [];
  sharedIs?: SharedResult;
  sharedToken = 'right-token';
  private cookie = false;

  async shares(id: string) {
    this.asked.push(`shares ${id}`);
    if (this.failWith) throw this.failWith;
    return this.sharesAre;
  }

  async share(id: string, { mode, days }: NewShare) {
    this.did.push(`share ${id} ${mode} ${days}`);
    const share: Share = {
      share_id: `s${this.sharesAre.length + 1}`, mode, state: 'working', made: '2026-12-20T11:00:00.000+00:00',
      made_by: 'Ada Example', expires: '2027-01-19T11:00:00.000+00:00', ended: null, opened: 0, downloaded: 0, last_used: null,
    };
    this.sharesAre = [share, ...this.sharesAre];
    return { share, link: `https://rapd3.example.org/shared/${share.share_id}#made-token` };
  }

  async endShare(id: string, shareId: string) {
    this.did.push(`end ${id} ${shareId}`);
    this.sharesAre = this.sharesAre.map((s) => (s.share_id === shareId ? { ...s, state: 'ended', ended: s.made } : s));
    return this.sharesAre.find((s) => s.share_id === shareId) as Share;
  }

  async openShared(id: string, token: string) {
    this.asked.push(`open ${id}`);
    if (token !== this.sharedToken) throw new HubError(404, 'this link does not work');
    this.cookie = true;
  }

  async sharedText(id: string, name: string) {
    this.asked.push(`shared text ${id} ${name}`);
    const text = this.texts.get(name);
    if (text === undefined) throw new HubError(404, `no file ${name}`);
    return text;
  }

  async shared(id: string) {
    this.asked.push(`shared ${id}`);
    if (!this.cookie || !this.sharedIs) throw new HubError(404, 'this link does not work');
    return this.sharedIs;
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
