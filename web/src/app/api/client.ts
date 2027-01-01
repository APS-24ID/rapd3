/**
 * The hub's API, typed from `/api/v1/openapi.json` (web design, section 9).
 *
 * `schema.d.ts` is generated (`npm run client`); CI fails if it differs from the
 * hub's description. Every read a page starts from returns the event log's head
 * as it was just before the read (`Rapd3-Event-Seq`), so the page can follow the
 * stream from there and miss nothing (section 6).
 */
import createClient from 'openapi-fetch';

import type { components, paths } from './schema';

type Schemas = components['schemas'];
export type Dataset = Schemas['DatasetOut'];
export type DatasetPage = Schemas['DatasetPage'];
export type Processing = Schemas['Processing'];
export type ProcessingJob = Schemas['ProcessingJob'];
export type KnownStructure = Schemas['KnownStructureOut'];
export type ResultFigures = Schemas['ResultFigures'];
export type HubEvent = Schemas['EventOut'];
export type Me = Schemas['Me'];
export type Person = Schemas['Person'];
export type Job = Schemas['JobOut'];
export type ResultDocument = Schemas['ResultDocument'];
export type ResultContext = Schemas['ResultContext'];
export type FileRef = Schemas['FileRef'];
/** What a result found, and with which programs, for a card. */
export type ResultSummary = Schemas['ResultSummary'];
export type Infrastructure = Schemas['InfrastructureOut'];
export type Machine = Infrastructure['machines'][number];
export type ProcessingPage = Schemas['ProcessingPage'];
export type Status = Schemas['StatusOut'];
export type Beamline = Schemas['BeamlineOut'];
export type Queue = Schemas['QueueOut'];
export type JobPlace = Schemas['JobPlace'];
export type Group = Schemas['GroupOut'];
/** A group's block of time at a beamline; `Session` in `hub.ts` is who is signed in. */
export type BeamSession = Schemas['SessionOut'];
export type SessionPage = Schemas['SessionPage'];
export type Project = Schemas['ProjectOut'];
export type ProjectPage = Schemas['ProjectPage'];
export type ProjectFile = Schemas['ProjectFileOut'];
export type Sample = Schemas['SampleOut'];
export type SamplePage = Schemas['SamplePage'];
export type GroupPage = Schemas['GroupPage'];
export type User = Schemas['UserOut'];
export type UserPage = Schemas['UserPage'];
/** A session's crystals, and what was collected from each. */
export type Timeline = Schemas['Timeline'];
export type Crystal = Schemas['CrystalOut'];
export type Collection = Schemas['Collection'];
/** A picture of a crystal, taken before a collection. */
export type Picture = Schemas['PictureOut'];
/** Someone in a group, and one of the groups of a user. */
export type Member = Schemas['MemberOut'];
export type Role = Member['roles'][number];
export type InGroup = Schemas['MembershipsOf'];
export type NewMember = Pick<Schemas['NewMember'], 'email' | 'user_name'> & { roles: Role[] };
/** A change asked of the system a record lives in (`docs/connector.md`). */
export type Asked = Schemas['RequestOut'];
/** A user or group as someone fills it in. */
export type Fields = Record<string, string | boolean | null>;
/** Projects and pucks of samples someone means to save (`sheet.py`). */
export type Draft = Schemas['Draft'];
export type Cell = string | number | Schemas['Spoilt'] | null;
export type Puck = Schemas['Puck'];
export type Row = Schemas['Row'];
export type SampleRow = Schemas['SampleRow'];
/** What saving a draft would change, and what is wrong with it. */
export type Plan = Schemas['Plan'];
export type Problem = Schemas['Problem'];
export type Item = Schemas['Item'];
export type Saved = Schemas['Saved'];
/** A group's projects and current pucks as a draft to change. */
export type Now = Schemas['Now'];
export type Upload = Schemas['UploadOut'];

/** A link to a result, as whoever may share it sees it: without its token. */
export type Share = Schemas['ShareOut'];
export type MadeShare = Schemas['MadeShare'];
export type NewShare = Schemas['NewShare'];
/** All that a link shows of a result, to someone with no account. */
export type SharedResult = Schemas['SharedResult'];

export const SEQ_HEADER = 'Rapd3-Event-Seq';
/** The most events one read of `/events` gives. */
export const EVENTS_PAGE = 500;

/** A read with the event seq it was made at. */
export interface Read<T> {
  data: T;
  seq: number;
}

export class HubError extends Error {
  constructor(
    readonly status: number,
    message: string,
  ) {
    super(`${status}: ${message}`);
    this.name = 'HubError';
  }
}

export interface DatasetQuery {
  state?: string;
  beamline?: string;
  session_id?: string;
  /** with kind, a sample's snapshots or runs (ADR 0018) */
  sample_id?: string;
  /** the datasets of a project's samples */
  project_id?: string;
  kind?: string;
  since?: string;
  before?: string;
  limit?: number;
}

/** What a list of sessions, projects or samples may be narrowed to. */
export interface RecordQuery {
  group_id?: string;
  include_retired?: boolean;
  before?: string;
  limit?: number;
}

/** What the lists of groups and of users may also be searched for. */
export interface PeopleQuery {
  search?: string;
  include_retired?: boolean;
  before?: string;
  limit?: number;
}

export interface SaveDraft {
  draft: Draft;
  fingerprint: string;
  /** Save the good rows although others have errors. */
  leaveOut?: boolean;
  /** The sheet it was read from, to be kept. */
  file?: { name: string; content: string };
}

export interface HubClient {
  datasets(query?: DatasetQuery): Promise<Read<DatasetPage>>;
  processing(datasetId: string): Promise<Read<Processing>>;
  /** Datasets as `datasets` gives them, each with its processing. */
  processingPage(query?: DatasetQuery): Promise<Read<ProcessingPage>>;
  /** Every beamline now, and what needs attention. */
  status(): Promise<Read<Status>>;
  /** The queue, what runs, and the last day's jobs without a result. */
  queue(): Promise<Read<Queue>>;
  /** Every event of a dataset after `after`, oldest first, read page by page. */
  datasetEvents(datasetId: string, after?: number): Promise<HubEvent[]>;
  group(groupId: string): Promise<Read<Group>>;
  groups(query?: PeopleQuery): Promise<Read<GroupPage>>;
  users(query?: PeopleQuery): Promise<Read<UserPage>>;
  user(userId: string): Promise<Read<User>>;
  groupsOf(userId: string): Promise<Read<InGroup[]>>;
  members(groupId: string): Promise<Read<Member[]>>;
  /**
   * These change people and groups, or ask it of the system they live in: then they give
   * the changes that wait.
   */
  addMember(groupId: string, who: NewMember): Promise<Asked[]>;
  setRoles(groupId: string, userId: string, roles: Role[]): Promise<Asked[]>;
  removeMember(groupId: string, userId: string): Promise<Asked[]>;
  makeUser(values: Fields): Promise<{ id: string; waiting: Asked[] }>;
  makeGroup(values: Fields): Promise<{ id: string; waiting: Asked[] }>;
  editUser(userId: string, changes: Fields): Promise<Asked[]>;
  editGroup(groupId: string, changes: Fields): Promise<Asked[]>;
  retire(kind: 'user' | 'group', id: string): Promise<Asked[]>;
  restore(kind: 'user' | 'group', id: string): Promise<Asked[]>;
  /** Changes asked of other systems: those waiting, and those refused and not dismissed. */
  changeRequests(of: { group_id?: string; record_id?: string }): Promise<Read<Asked[]>>;
  /** Asks for a change no more. */
  withdraw(changeId: string): Promise<void>;
  /** A refusal has been read. */
  dismiss(changeId: string): Promise<void>;
  /** The group's projects and its current pucks, or those named that it has, as a draft. */
  sheetNow(groupId: string, pucks?: string[]): Promise<Read<Now>>;
  /** The draft in an .xlsx sheet. Writes nothing. */
  readSheet(groupId: string, file: Blob): Promise<Draft>;
  /** What saving a draft would do. Writes nothing. */
  checkDraft(groupId: string, draft: Draft): Promise<Plan>;
  /** Saves just what was checked; refused (409) if that would now be another thing. */
  saveDraft(groupId: string, save: SaveDraft): Promise<Saved>;
  /** The sheets saved for the group, newest first. */
  sheetUploads(groupId: string): Promise<Upload[]>;
  /** Keeps a file of a project; one that differs under a name in use is refused (409). */
  addProjectFile(projectId: string, file: File, kind: string, goesWith?: string): Promise<void>;
  sessions(query?: RecordQuery): Promise<Read<SessionPage>>;
  session(sessionId: string): Promise<Read<BeamSession>>;
  /** Every crystal of a session, the newest `most` with what was collected from them. */
  timeline(sessionId: string, most?: number): Promise<Read<Timeline>>;
  /** The pictures of the crystal taken for a dataset. */
  datasetPictures(datasetId: string): Promise<Picture[]>;
  projects(query?: RecordQuery): Promise<Read<ProjectPage>>;
  project(projectId: string): Promise<Read<Project>>;
  /** Its models, free sets and other files. */
  projectFiles(projectId: string): Promise<Read<ProjectFile[]>>;
  samples(query?: RecordQuery & { project_id?: string; session_id?: string }): Promise<Read<SamplePage>>;
  /** What of rapd3 runs where. */
  infrastructure(): Promise<Infrastructure>;
  /** Whether the hub has sign-in on, and who is signed in. */
  me(): Promise<Me>;
  /** Ends this browser's session on the hub. */
  signOut(): Promise<void>;
  /** A result as it was made; it never changes, so the page follows no stream. */
  result(resultId: string): Promise<ResultDocument>;
  /** What the result's page shows beside it: its job, dataset and ledger entry. */
  resultContext(resultId: string): Promise<ResultContext>;
  /** Its summary and programs alone, for a card. */
  resultSummary(resultId: string): Promise<ResultSummary>;
  /** A result's file as text, such as its log. */
  resultText(resultId: string, name: string): Promise<string>;
  /** The links made to a result, newest first. */
  shares(resultId: string): Promise<Share[]>;
  /** Makes a link; the hub gives its address this once. */
  share(resultId: string, share: NewShare): Promise<MadeShare>;
  endShare(resultId: string, shareId: string): Promise<Share>;
  /** Gives the hub a link's token, for a cookie good for that link alone. */
  openShared(shareId: string, token: string): Promise<void>;
  /** A file of an opened link as text. */
  sharedText(shareId: string, name: string): Promise<string>;
  /** What an opened link shows. */
  shared(shareId: string): Promise<SharedResult>;
}

/**
 * Where to send the browser to sign in, to come back to `next`. Signing in is a
 * whole-page visit to the hub, which sends it on to the provider and keeps the
 * session in a cookie scripts cannot read (`sign_in.py`).
 */
export function signInUrl(next: string): string {
  return `/api/v1/sign-in?next=${encodeURIComponent(next)}`;
}

/**
 * `unauthorized` is called whenever the hub answers 401: the session has ended,
 * or was never there.
 */
export function hubClient(
  baseUrl: string = globalThis.location?.origin ?? '',
  fetch: typeof globalThis.fetch = (...args) => globalThis.fetch(...args),
  unauthorized: () => void = () => {},
): HubClient {
  const watched: typeof globalThis.fetch = async (...args) => {
    const response = await fetch(...args);
    if (response.status === 401) {
      unauthorized();
    }
    return response;
  };
  const api = createClient<paths>({ baseUrl, fetch: watched });

  function seqOf(response: Response): number {
    const value = response.headers.get(SEQ_HEADER);
    const seq = value === null ? NaN : Number(value);
    if (!Number.isInteger(seq) || seq < 0) {
      throw new HubError(response.status, `the hub sent no ${SEQ_HEADER} with this read`);
    }
    return seq;
  }

  function ok<T>(got: { data?: T; error?: unknown; response: Response }): T {
    if (got.data !== undefined && got.response.ok) {
      return got.data;
    }
    throw new HubError(got.response.status, detail(got.error) ?? got.response.statusText);
  }

  /** Sends a file as it is, which the typed client does not. */
  async function sent<T>(address: string, method: string, body: Blob, type: string): Promise<T> {
    const response = await watched(baseUrl + address, {
      method,
      body,
      headers: { 'Content-Type': type },
    });
    const answer: unknown = await response.json().catch(() => undefined);
    if (!response.ok) {
      throw new HubError(response.status, detail(answer) ?? response.statusText);
    }
    return answer as T;
  }

  /** What a change to one record gave: it is done, or it waits (202). */
  function waiting(got: { data?: unknown; error?: unknown; response: Response }): Asked[] {
    const data = ok(got);
    return got.response.status === 202 ? [data as Asked] : [];
  }

  const one = (id: string) => ({ params: { path: { record_id: id } } });
  const member = (group: string, user: string) => ({
    params: { path: { group_id: group, user_id: user } },
  });

  return {
    async datasets(query = {}) {
      const got = await api.GET('/api/v1/datasets', { params: { query } });
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async processingPage(query = {}) {
      const got = await api.GET('/api/v1/processing', { params: { query } });
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async status() {
      const got = await api.GET('/api/v1/status');
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async queue() {
      const got = await api.GET('/api/v1/queue');
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async group(groupId) {
      const got = await api.GET('/api/v1/groups/{record_id}', {
        params: { path: { record_id: groupId } },
      });
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async groups(query = {}) {
      const got = await api.GET('/api/v1/groups', { params: { query } });
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async users(query = {}) {
      const got = await api.GET('/api/v1/users', { params: { query } });
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async user(userId) {
      const got = await api.GET('/api/v1/users/{record_id}', one(userId));
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async groupsOf(userId) {
      const got = await api.GET('/api/v1/users/{user_id}/groups', {
        params: { path: { user_id: userId } },
      });
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async members(groupId) {
      const got = await api.GET('/api/v1/groups/{group_id}/members', {
        params: { path: { group_id: groupId } },
      });
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async addMember(groupId, who) {
      const got = await api.POST('/api/v1/groups/{group_id}/members', {
        params: { path: { group_id: groupId } },
        body: who,
      });
      return ok(got).waiting;
    },

    async setRoles(groupId, userId, roles) {
      const at = '/api/v1/groups/{group_id}/members/{user_id}';
      return ok(await api.PATCH(at, { ...member(groupId, userId), body: { roles } })).waiting;
    },

    async removeMember(groupId, userId) {
      const at = '/api/v1/groups/{group_id}/members/{user_id}';
      return ok(await api.DELETE(at, member(groupId, userId))).waiting;
    },

    async makeUser(values) {
      const got = await api.POST('/api/v1/users', { body: values as Schemas['NewUser'] });
      const data = ok(got);
      const id = got.response.status === 202 ? (data as Asked).record_id : (data as User).user_id;
      return { id, waiting: waiting(got) };
    },

    async makeGroup(values) {
      const got = await api.POST('/api/v1/groups', { body: values as Schemas['NewGroup'] });
      const data = ok(got);
      const id = got.response.status === 202 ? (data as Asked).record_id : (data as Group).group_id;
      return { id, waiting: waiting(got) };
    },

    async editUser(userId, changes) {
      const body = changes as Schemas['UserEdit'];
      return waiting(await api.PATCH('/api/v1/users/{record_id}', { ...one(userId), body }));
    },

    async editGroup(groupId, changes) {
      const body = changes as Schemas['GroupEdit'];
      return waiting(await api.PATCH('/api/v1/groups/{record_id}', { ...one(groupId), body }));
    },

    async retire(kind, id) {
      return waiting(await api.POST(`/api/v1/${kind}s/{record_id}/retire`, one(id)));
    },

    async restore(kind, id) {
      return waiting(await api.POST(`/api/v1/${kind}s/{record_id}/restore`, one(id)));
    },

    async changeRequests(query) {
      const got = await api.GET('/api/v1/change-requests', { params: { query } });
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async withdraw(changeId) {
      const params = { path: { change_id: changeId } };
      ok(await api.POST('/api/v1/change-requests/{change_id}/withdraw', { params }));
    },

    async dismiss(changeId) {
      const params = { path: { change_id: changeId } };
      ok(await api.POST('/api/v1/change-requests/{change_id}/dismiss', { params }));
    },

    async sheetNow(groupId, pucks) {
      const got = await api.GET('/api/v1/groups/{group_id}/sample-sheet/now', {
        params: { path: { group_id: groupId }, query: { puck: pucks } },
      });
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async readSheet(groupId, file) {
      return sent<Draft>(`${sheetAddress(groupId)}/read`, 'POST', file, SHEET_TYPE);
    },

    async checkDraft(groupId, draft) {
      return ok(
        await api.POST('/api/v1/groups/{group_id}/sample-sheet/check', {
          params: { path: { group_id: groupId } },
          body: draft,
        }),
      );
    },

    async saveDraft(groupId, { draft, fingerprint, leaveOut = false, file }) {
      return ok(
        await api.POST('/api/v1/groups/{group_id}/sample-sheet/save', {
          params: { path: { group_id: groupId } },
          body: { draft, fingerprint, leave_out: leaveOut, file: file ?? null },
        }),
      );
    },

    async sheetUploads(groupId) {
      return ok(
        await api.GET('/api/v1/groups/{group_id}/sample-sheet/uploads', {
          params: { path: { group_id: groupId } },
        }),
      );
    },

    async addProjectFile(projectId, file, kind, goesWith) {
      const query = new URLSearchParams({ kind });
      if (goesWith) query.set('goes_with', goesWith);
      const address = `${projectFile(projectId, file.name)}?${query}`;
      await sent(address, 'PUT', file, 'application/octet-stream');
    },

    async sessions(query = {}) {
      const got = await api.GET('/api/v1/sessions', { params: { query } });
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async session(sessionId) {
      const got = await api.GET('/api/v1/sessions/{record_id}', {
        params: { path: { record_id: sessionId } },
      });
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async projects(query = {}) {
      const got = await api.GET('/api/v1/projects', { params: { query } });
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async project(projectId) {
      const got = await api.GET('/api/v1/projects/{record_id}', {
        params: { path: { record_id: projectId } },
      });
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async projectFiles(projectId) {
      const got = await api.GET('/api/v1/projects/{project_id}/files', {
        params: { path: { project_id: projectId } },
      });
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async samples(query = {}) {
      const got = await api.GET('/api/v1/samples', { params: { query } });
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async infrastructure() {
      return ok(await api.GET('/api/v1/infrastructure'));
    },

    async processing(datasetId) {
      const got = await api.GET('/api/v1/datasets/{dataset_id}/processing', {
        params: { path: { dataset_id: datasetId } },
      });
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async datasetEvents(datasetId, after = 0) {
      const all: HubEvent[] = [];
      let from: number = after;
      for (;;) {
        const got = await api.GET('/api/v1/events', {
          params: { query: { dataset_id: datasetId, after: from, limit: EVENTS_PAGE } },
        });
        const page: HubEvent[] = ok(got);
        all.push(...page);
        if (page.length < EVENTS_PAGE) {
          return all;
        }
        from = page[page.length - 1].seq;
      }
    },

    async me() {
      return ok(await api.GET('/api/v1/me'));
    },

    async signOut() {
      const got = await api.POST('/api/v1/sign-out');
      if (!got.response.ok) {
        throw new HubError(got.response.status, detail(got.error) ?? got.response.statusText);
      }
    },

    async result(resultId) {
      return ok(
        await api.GET('/api/v1/results/{result_id}', { params: { path: { result_id: resultId } } }),
      );
    },

    async timeline(sessionId, most) {
      const got = await api.GET('/api/v1/sessions/{record_id}/timeline', {
        params: { path: { record_id: sessionId }, query: { most } },
      });
      return { data: ok(got), seq: seqOf(got.response) };
    },

    async datasetPictures(datasetId) {
      return ok(
        await api.GET('/api/v1/datasets/{dataset_id}/pictures', {
          params: { path: { dataset_id: datasetId } },
        }),
      );
    },

    async resultContext(resultId) {
      return ok(
        await api.GET('/api/v1/results/{result_id}/context', {
          params: { path: { result_id: resultId } },
        }),
      );
    },

    async resultSummary(resultId) {
      return ok(
        await api.GET('/api/v1/results/{result_id}/summary', {
          params: { path: { result_id: resultId } },
        }),
      );
    },

    async resultText(resultId, name) {
      const response = await watched(resultFile(resultId, name, baseUrl));
      if (!response.ok) throw new HubError(response.status, response.statusText);
      return response.text();
    },

    async shares(resultId) {
      const params = { path: { result_id: resultId } };
      return ok(await api.GET('/api/v1/results/{result_id}/shares', { params }));
    },

    async share(resultId, share) {
      const params = { path: { result_id: resultId } };
      return ok(await api.POST('/api/v1/results/{result_id}/shares', { params, body: share }));
    },

    async endShare(resultId, shareId) {
      const params = { path: { result_id: resultId, share_id: shareId } };
      return ok(await api.POST('/api/v1/results/{result_id}/shares/{share_id}/end', { params }));
    },

    async openShared(shareId, token) {
      const got = await api.POST('/api/v1/shared/{share_id}/open', {
        params: { path: { share_id: shareId } },
        body: { token },
      });
      if (!got.response.ok) {
        throw new HubError(got.response.status, detail(got.error) ?? got.response.statusText);
      }
    },

    async sharedText(shareId, name) {
      const response = await watched(baseUrl + sharedFile(shareId, name));
      if (!response.ok) throw new HubError(response.status, response.statusText);
      return response.text();
    },

    async shared(shareId) {
      const params = { path: { share_id: shareId } };
      return ok(await api.GET('/api/v1/shared/{share_id}', { params }));
    },
  };
}

/** Where a result's file is downloaded from. */
export function resultFile(resultId: string, name: string, baseUrl = ''): string {
  return `${baseUrl}/api/v1/results/${encodeURIComponent(resultId)}/files/${encodeURIComponent(name)}`;
}

/** Where a file of an opened link is downloaded from. */
export function sharedFile(shareId: string, name: string): string {
  return `/api/v1/shared/${encodeURIComponent(shareId)}/files/${encodeURIComponent(name)}`;
}

/** Where a crystal's picture is. */
export function pictureFile(pictureId: string): string {
  return `/api/v1/pictures/${encodeURIComponent(pictureId)}/file`;
}

/** Where a project's file is downloaded from. */
export function projectFile(projectId: string, name: string): string {
  return `/api/v1/projects/${encodeURIComponent(projectId)}/files/${encodeURIComponent(name)}`;
}

const SHEET_TYPE = 'application/vnd.openxmlformats-officedocument.spreadsheetml.sheet';

function sheetAddress(groupId: string): string {
  return `/api/v1/groups/${encodeURIComponent(groupId)}/sample-sheet`;
}

/** Where a group's sheet is downloaded from: all its pucks, or a blank one. */
export function sheetDownload(groupId: string, blank = false): string {
  return `${sheetAddress(groupId)}/download${blank ? '?blank=true' : ''}`;
}

/** Where a sheet is downloaded from as it was uploaded. */
export function sheetUpload(groupId: string, uploadId: string): string {
  return `${sheetAddress(groupId)}/uploads/${encodeURIComponent(uploadId)}`;
}

/** FastAPI's `{"detail": ...}`, as a sentence. */
function detail(error: unknown): string | undefined {
  if (error && typeof error === 'object' && 'detail' in error) {
    const d = (error as { detail: unknown }).detail;
    if (typeof d === 'string') {
      return d;
    }
    if (Array.isArray(d)) {
      return d.map((e) => (e && typeof e === 'object' && 'msg' in e ? String(e.msg) : '')).join('; ');
    }
  }
  return undefined;
}
