import {
  CaptionSegment,
  ChatMessage,
  ClipItem,
  DashboardStats,
  DiscoverFavorite,
  DiscoverPlaylist,
  DiscoverMessage,
  DiscoverSession,
  DiscoveryRecommendation,
  ProjectItem,
  SystemStatus,
} from "./types";

export const API_BASE = "";

const STORAGE_KEYS = {
  status: "podly_mock_status_v1",
  projects: "podly_mock_projects_v1",
  chat: "podly_mock_chat_v1",
  sessions: "podly_mock_sessions_v1",
  favorites: "podly_mock_favorites_v1",
  playlists: "podly_mock_playlists_v1",
};

const delay = (ms = 120) => new Promise((resolve) => setTimeout(resolve, ms));

function uid(prefix = "id"): string {
  return `${prefix}_${Date.now().toString(36)}_${Math.random()
    .toString(36)
    .slice(2, 7)}`;
}

function nowIso(): string {
  return new Date().toISOString();
}

function canUseStorage(): boolean {
  return typeof window !== "undefined" && typeof window.localStorage !== "undefined";
}

function readStorage<T>(key: string, fallback: T): T {
  if (!canUseStorage()) return fallback;
  try {
    const raw = window.localStorage.getItem(key);
    if (!raw) return fallback;
    return JSON.parse(raw) as T;
  } catch {
    return fallback;
  }
}

function writeStorage<T>(key: string, value: T): T {
  if (!canUseStorage()) return value;
  try {
    window.localStorage.setItem(key, JSON.stringify(value));
  } catch {
    // ignore storage quota errors
  }
  return value;
}

const DEFAULT_STATUS: SystemStatus = {
  status: "ok",
  mode: "local-mock",
  api_connected: false,
  providers: {
    groq: { configured: false },
    openai: { configured: false },
    gemini: { configured: false },
  },
} as unknown as SystemStatus;

const SAMPLE_RECOMMENDATIONS: Record<
  "music" | "podcast",
  DiscoveryRecommendation[]
> = {
  music: [
    {
      id: "rec_m_1",
      kind: "music",
      title: "Midnight Study Rain",
      creator: "Lo-Fi Atelier",
      url: "https://example.com/music/midnight-study-rain",
      source: "Local Mock",
      artwork_url: "",
      preview_url: "",
      duration_label: "3:18",
      reason: "Ambiance douce et régulière pour se concentrer sans paroles.",
    },
    {
      id: "rec_m_2",
      kind: "music",
      title: "Warm Piano Breeze",
      creator: "Calm Keys",
      url: "https://example.com/music/warm-piano-breeze",
      source: "Local Mock",
      artwork_url: "",
      preview_url: "",
      duration_label: "2:54",
      reason: "Notes de piano apaisantes pour réviser ou lire.",
    },
    {
      id: "rec_m_3",
      kind: "music",
      title: "Morning Sunbeams",
      creator: "Bright Acoustic",
      url: "https://example.com/music/morning-sunbeams",
      source: "Local Mock",
      artwork_url: "",
      preview_url: "",
      duration_label: "3:05",
      reason: "Rythme léger et positif pour garder le moral.",
    },
    {
      id: "rec_m_4",
      kind: "music",
      title: "Deep Focus Pulse",
      creator: "Synth Lab",
      url: "https://example.com/music/deep-focus-pulse",
      source: "Local Mock",
      artwork_url: "",
      preview_url: "",
      duration_label: "4:12",
      reason: "Nappe électronique stable idéale pour coder ou travailler.",
    },
  ],
  podcast: [
    {
      id: "rec_p_1",
      kind: "podcast",
      title: "Méthodes de révision efficaces",
      creator: "Esprit Clair",
      url: "https://example.com/podcast/revision-efficace",
      source: "Local Mock",
      artwork_url: "",
      preview_url: "",
      duration_label: "18:40",
      reason: "Conseils courts et concrets pour organiser son temps d'étude.",
    },
    {
      id: "rec_p_2",
      kind: "podcast",
      title: "Comprendre les réseaux & systèmes",
      creator: "Tech Décryptage",
      url: "https://example.com/podcast/reseaux-systemes",
      source: "Local Mock",
      artwork_url: "",
      preview_url: "",
      duration_label: "24:15",
      reason: "Explications claires avec des exemples simples du quotidien.",
    },
    {
      id: "rec_p_3",
      kind: "podcast",
      title: "Pause calme après une longue journée",
      creator: "Sérénité Audio",
      url: "https://example.com/podcast/pause-calme",
      source: "Local Mock",
      artwork_url: "",
      preview_url: "",
      duration_label: "14:20",
      reason: "Format court pour souffler et relâcher la pression.",
    },
  ],
};

function buildMoodReply(
  message: string,
  mode: "all" | "music" | "podcast",
  mood?: string
): { text: string; recommendations: DiscoveryRecommendation[] } {
  const textLower = `${mood || ""} ${message}`.toLowerCase();

  let detectedMood = mood || "Calme";
  let replyText = `Voici une sélection locale pour l'ambiance **${detectedMood}** (mode démo sans backend).`;

  if (textLower.includes("triste") || textLower.includes("sad")) {
    detectedMood = "Triste";
    replyText =
      "Douceur et réconfort : voici des morceaux et épisodes calmes pour accompagner ce moment.";
  } else if (
    textLower.includes("joyeuse") ||
    textLower.includes("happy") ||
    textLower.includes("joy")
  ) {
    detectedMood = "Joyeuse";
    replyText =
      "Énergie positive : voici de quoi mettre un peu de lumière et de dynamisme.";
  } else if (
    textLower.includes("concentr") ||
    textLower.includes("focus") ||
    textLower.includes("étude") ||
    textLower.includes("etudier") ||
    textLower.includes("stud")
  ) {
    detectedMood = "Concentrée";
    replyText =
      "Mode concentration activé : voici des pistes calmes et structurées pour étudier.";
  } else {
    replyText = `Ambiance **${detectedMood}** : voici des suggestions prêtes à être explorées ou ajoutées aux favoris.`;
  }

  let items: DiscoveryRecommendation[] = [];
  if (mode === "music") {
    items = SAMPLE_RECOMMENDATIONS.music;
  } else if (mode === "podcast") {
    items = SAMPLE_RECOMMENDATIONS.podcast;
  } else {
    items = [
      ...SAMPLE_RECOMMENDATIONS.music.slice(0, 2),
      ...SAMPLE_RECOMMENDATIONS.podcast.slice(0, 2),
    ];
  }

  if (message.trim()) {
    replyText += ` (Requête : "${message.trim()}")`;
  }

  return { text: replyText, recommendations: items };
}

function makeSampleClips(projectId: string, title: string): ClipItem[] {
  return [0, 1, 2, 3].map((idx) => ({
    id: `${projectId}_clip_${idx + 1}`,
    project_id: projectId,
    title: `${title} — Extrait ${idx + 1}`,
    start_time: idx * 30,
    end_time: idx * 30 + 28,
    is_selected: idx === 0,
    captions: [
      {
        start: idx * 30,
        end: idx * 30 + 6,
        text: `Point clé #${idx + 1} sur ${title}`,
      },
    ],
    hooks: [
      `Tu ne vas pas croire ce point sur ${title}...`,
      `3 secondes pour comprendre l'essentiel :`,
    ],
    social_title: `${title} | Clip #${idx + 1}`,
    social_description: `Extrait généré en mode local pour ${title}.`,
    hashtags: ["#podlyai", "#clip", "#local"],
  })) as unknown as ClipItem[];
}

export const api = {
  getStatus: async (): Promise<SystemStatus> => {
    await delay(60);
    return readStorage<SystemStatus>(STORAGE_KEYS.status, DEFAULT_STATUS);
  },

  saveApiKey: async (
    provider: "groq" | "openai" | "gemini",
    _apiKey: string
  ): Promise<SystemStatus> => {
    await delay(100);
    const current = readStorage<SystemStatus>(
      STORAGE_KEYS.status,
      DEFAULT_STATUS
    );
    const updated = {
      ...current,
      providers: {
        ...(current as unknown as { providers: Record<string, { configured: boolean }> })
          .providers,
        [provider]: { configured: true },
      },
    } as unknown as SystemStatus;
    return writeStorage(STORAGE_KEYS.status, updated);
  },

  getStats: async (): Promise<DashboardStats> => {
    await delay(80);
    const projects = readStorage<ProjectItem[]>(STORAGE_KEYS.projects, []);
    const favorites = readStorage<DiscoverFavorite[]>(STORAGE_KEYS.favorites, []);
    return {
      total_projects: projects.length,
      total_clips: projects.reduce(
        (acc, p) => acc + ((p as unknown as { clips?: unknown[] }).clips?.length || 0),
        0
      ),
      favorites_count: favorites.length,
    } as unknown as DashboardStats;
  },

  listProjects: async (q?: string, status?: string): Promise<ProjectItem[]> => {
    await delay(80);
    let projects = readStorage<ProjectItem[]>(STORAGE_KEYS.projects, []);
    if (status && status !== "all") {
      projects = projects.filter(
        (p) => (p as unknown as { status?: string }).status === status
      );
    }
    if (q && q.trim()) {
      const term = q.trim().toLowerCase();
      projects = projects.filter((p) =>
        String((p as unknown as { title?: string }).title || "")
          .toLowerCase()
          .includes(term)
      );
    }
    return projects;
  },

  getProject: async (id: string): Promise<ProjectItem> => {
    await delay(80);
    const projects = readStorage<ProjectItem[]>(STORAGE_KEYS.projects, []);
    const found = projects.find((p) => p.id === id);
    if (!found) {
      throw new Error("Projet introuvable en local.");
    }
    return found;
  },

  deleteProject: async (id: string): Promise<{ deleted: boolean }> => {
    await delay(80);
    const projects = readStorage<ProjectItem[]>(STORAGE_KEYS.projects, []);
    const next = projects.filter((p) => p.id !== id);
    writeStorage(STORAGE_KEYS.projects, next);
    return { deleted: true };
  },

  updateProjectSettings: async (
    id: string,
    payload: Partial<
      Pick<
        ProjectItem,
        | "title"
        | "caption_style"
        | "caption_font_size"
        | "aspect_ratio"
        | "target_platform"
      >
    >
  ): Promise<ProjectItem> => {
    await delay(80);
    const projects = readStorage<ProjectItem[]>(STORAGE_KEYS.projects, []);
    const updated = projects.map((p) =>
      p.id === id ? ({ ...p, ...payload, updated_at: nowIso() } as ProjectItem) : p
    );
    writeStorage(STORAGE_KEYS.projects, updated);
    return updated.find((p) => p.id === id) as ProjectItem;
  },

  analyzeProject: async (
    id: string,
    _instruction = "",
    count = 4
  ): Promise<ProjectItem> => {
    await delay(200);
    const projects = readStorage<ProjectItem[]>(STORAGE_KEYS.projects, []);
    const updated = projects.map((p) => {
      if (p.id !== id) return p;
      const pTitle = String((p as unknown as { title?: string }).title || "Projet");
      const clips = makeSampleClips(p.id, pTitle).slice(0, Math.max(1, count));
      return {
        ...p,
        status: "analyzed",
        clips,
        updated_at: nowIso(),
      } as ProjectItem;
    });
    writeStorage(STORAGE_KEYS.projects, updated);
    return updated.find((p) => p.id === id) as ProjectItem;
  },

  renderProject: async (id: string): Promise<ProjectItem> => {
    await delay(200);
    const projects = readStorage<ProjectItem[]>(STORAGE_KEYS.projects, []);
    const updated = projects.map((p) =>
      p.id === id
        ? ({ ...p, status: "rendered", updated_at: nowIso() } as ProjectItem)
        : p
    );
    writeStorage(STORAGE_KEYS.projects, updated);
    return updated.find((p) => p.id === id) as ProjectItem;
  },

  updateClip: async (
    clipId: string,
    payload: {
      title?: string;
      start_time?: number;
      end_time?: number;
      captions?: CaptionSegment[];
      is_selected?: boolean;
      hooks?: string[];
      social_title?: string;
      social_description?: string;
      hashtags?: string[];
    }
  ): Promise<ClipItem> => {
    await delay(80);
    const projects = readStorage<ProjectItem[]>(STORAGE_KEYS.projects, []);
    let updatedClip: ClipItem | null = null;
    const nextProjects = projects.map((p) => {
      const pObj = p as unknown as { clips?: ClipItem[] };
      if (!Array.isArray(pObj.clips)) return p;
      const nextClips = pObj.clips.map((c) => {
        if (c.id !== clipId) return c;
        updatedClip = { ...c, ...payload } as ClipItem;
        return updatedClip;
      });
      return { ...p, clips: nextClips } as ProjectItem;
    });
    writeStorage(STORAGE_KEYS.projects, nextProjects);
    if (!updatedClip) {
      return { id: clipId, ...payload } as unknown as ClipItem;
    }
    return updatedClip;
  },

  regenerateClip: async (clipId: string): Promise<ClipItem> => {
    await delay(120);
    return api.updateClip(clipId, {
      social_description: "Version régénérée localement sans API externe.",
    });
  },

  regenerateClipHooks: async (clipId: string): Promise<ClipItem> => {
    await delay(120);
    return api.updateClip(clipId, {
      hooks: [
        "Écoute bien ces 5 secondes...",
        "L'idée principale résumée simplement :",
        "À garder en tête pour la suite :",
      ],
    });
  },

  getChatHistory: async (
    projectId?: string | null
  ): Promise<ChatMessage[]> => {
    await delay(60);
    const all = readStorage<ChatMessage[]>(STORAGE_KEYS.chat, []);
    if (!projectId) return all;
    return all.filter(
      (m) => (m as unknown as { project_id?: string | null }).project_id === projectId
    );
  },

  sendChat: async (
    message: string,
    projectId?: string | null
  ): Promise<{
    assistant_message: ChatMessage;
    project: ProjectItem | null;
    clips: ClipItem[];
  }> => {
    await delay(150);
    const all = readStorage<ChatMessage[]>(STORAGE_KEYS.chat, []);
    const userMsg = {
      id: uid("msg"),
      role: "user",
      content: message,
      created_at: nowIso(),
      project_id: projectId || null,
    } as unknown as ChatMessage;

    const assistantMsg = {
      id: uid("msg"),
      role: "assistant",
      content: `Mode local actif : j'ai bien reçu "${message}". Aucun serveur externe n'est requis pour cette démo.`,
      created_at: nowIso(),
      project_id: projectId || null,
    } as unknown as ChatMessage;

    writeStorage(STORAGE_KEYS.chat, [...all, userMsg, assistantMsg]);

    return {
      assistant_message: assistantMsg,
      project: null,
      clips: [],
    };
  },

  getDiscoverSessions: async (): Promise<DiscoverSession[]> => {
    await delay(60);
    return readStorage<DiscoverSession[]>(STORAGE_KEYS.sessions, []);
  },

  getDiscoverSession: async (
    sessionId: string
  ): Promise<{ session: DiscoverSession; messages: DiscoverMessage[] }> => {
    await delay(60);
    const sessions = readStorage<DiscoverSession[]>(STORAGE_KEYS.sessions, []);
    const session =
      sessions.find((s) => s.id === sessionId) ||
      ({
        id: sessionId,
        title: "Session locale",
        created_at: nowIso(),
      } as unknown as DiscoverSession);
    const messages = await api.getDiscoverChat(sessionId);
    return { session, messages };
  },

  deleteDiscoverSession: async (
    sessionId: string
  ): Promise<{ deleted: boolean }> => {
    await delay(60);
    const sessions = readStorage<DiscoverSession[]>(STORAGE_KEYS.sessions, []);
    writeStorage(
      STORAGE_KEYS.sessions,
      sessions.filter((s) => s.id !== sessionId)
    );
    return { deleted: true };
  },

  listFavorites: async (): Promise<DiscoverFavorite[]> => {
    await delay(60);
    return readStorage<DiscoverFavorite[]>(STORAGE_KEYS.favorites, []);
  },

  exploreRecommendations: async (
    kind: "music" | "podcast",
    query: string
  ): Promise<DiscoveryRecommendation[]> => {
    await delay(100);
    const base = SAMPLE_RECOMMENDATIONS[kind] || [];
    if (!query.trim()) return base;
    const q = query.trim().toLowerCase();
    const filtered = base.filter(
      (item) =>
        item.title.toLowerCase().includes(q) ||
        item.creator.toLowerCase().includes(q) ||
        item.reason.toLowerCase().includes(q)
    );
    return filtered.length > 0 ? filtered : base;
  },

  addFavorite: async (
    rec: DiscoveryRecommendation
  ): Promise<DiscoverFavorite> => {
    await delay(80);
    const current = readStorage<DiscoverFavorite[]>(STORAGE_KEYS.favorites, []);
    const fav = {
      id: rec.id || uid("fav"),
      kind: rec.kind,
      title: rec.title,
      creator: rec.creator,
      url: rec.url,
      source: rec.source || "Local Mock",
      artwork_url: rec.artwork_url || "",
      preview_url: rec.preview_url || "",
      duration_label: rec.duration_label || "",
      reason: rec.reason || "",
      created_at: nowIso(),
    } as unknown as DiscoverFavorite;

    const next = [fav, ...current.filter((f) => f.title !== fav.title)];
    writeStorage(STORAGE_KEYS.favorites, next);
    return fav;
  },

  deleteFavorite: async (favId: string): Promise<{ deleted: boolean }> => {
    await delay(60);
    const current = readStorage<DiscoverFavorite[]>(STORAGE_KEYS.favorites, []);
    writeStorage(
      STORAGE_KEYS.favorites,
      current.filter((f) => f.id !== favId)
    );
    return { deleted: true };
  },

  listPlaylists: async (): Promise<DiscoverPlaylist[]> => {
    await delay(60);
    return readStorage<DiscoverPlaylist[]>(STORAGE_KEYS.playlists, []);
  },

  savePlaylist: async (playlist: {
    title: string;
    mood: string;
    items: DiscoveryRecommendation[];
  }): Promise<DiscoverPlaylist> => {
    await delay(80);
    const current = readStorage<DiscoverPlaylist[]>(STORAGE_KEYS.playlists, []);
    const created = {
      id: uid("pl"),
      title: playlist.title || `Playlist ${playlist.mood}`,
      mood: playlist.mood,
      items: playlist.items,
      created_at: nowIso(),
    } as unknown as DiscoverPlaylist;
    writeStorage(STORAGE_KEYS.playlists, [created, ...current]);
    return created;
  },

  deletePlaylist: async (
    playlistId: string
  ): Promise<{ deleted: boolean }> => {
    await delay(60);
    const current = readStorage<DiscoverPlaylist[]>(STORAGE_KEYS.playlists, []);
    writeStorage(
      STORAGE_KEYS.playlists,
      current.filter((p) => p.id !== playlistId)
    );
    return { deleted: true };
  },

  getDiscoverChat: async (
    _sessionId?: string | null
  ): Promise<DiscoverMessage[]> => {
    await delay(60);
    return readStorage<DiscoverMessage[]>("podly_mock_discover_msgs_v1", []);
  },

  sendDiscoverChat: async (
    message: string,
    sessionId?: string | null,
    mode: "all" | "music" | "podcast" = "all",
    mood?: string
  ): Promise<{ session: DiscoverSession; assistant_message: DiscoverMessage }> => {
    await delay(140);
    const activeSessionId = sessionId || uid("sess");
    const sessions = readStorage<DiscoverSession[]>(STORAGE_KEYS.sessions, []);
    let session = sessions.find((s) => s.id === activeSessionId);

    if (!session) {
      session = {
        id: activeSessionId,
        title: message.slice(0, 36) || mood || "Nouvelle exploration",
        created_at: nowIso(),
      } as unknown as DiscoverSession;
      writeStorage(STORAGE_KEYS.sessions, [session, ...sessions]);
    }

    const { text, recommendations } = buildMoodReply(message, mode, mood);
    const prevMsgs = readStorage<DiscoverMessage[]>(
      "podly_mock_discover_msgs_v1",
      []
    );

    const userMsg = {
      id: uid("dmsg"),
      role: "user",
      content: message || mood || "",
      created_at: nowIso(),
    } as unknown as DiscoverMessage;

    const assistantMsg = {
      id: uid("dmsg"),
      role: "assistant",
      content: text,
      recommendations,
      created_at: nowIso(),
    } as unknown as DiscoverMessage;

    writeStorage("podly_mock_discover_msgs_v1", [
      ...prevMsgs,
      userMsg,
      assistantMsg,
    ]);

    return {
      session,
      assistant_message: assistantMsg,
    };
  },

  clearDiscoverChat: async (): Promise<{ cleared: boolean }> => {
    await delay(60);
    writeStorage("podly_mock_discover_msgs_v1", []);
    return { cleared: true };
  },

  uploadPodcast: (
    file: File,
    onProgress: (pct: number) => void,
    targetPlatform = "TikTok"
  ): Promise<ProjectItem> =>
    new Promise((resolve) => {
      onProgress(40);
      setTimeout(() => {
        onProgress(100);
        const id = uid("proj");
        const cleanTitle = file.name.replace(/\.[^/.]+$/, "") || "Podcast local";
        const project = {
          id,
          title: cleanTitle,
          status: "analyzed",
          target_platform: targetPlatform,
          created_at: nowIso(),
          updated_at: nowIso(),
          clips: makeSampleClips(id, cleanTitle),
        } as unknown as ProjectItem;

        const existing = readStorage<ProjectItem[]>(STORAGE_KEYS.projects, []);
        writeStorage(STORAGE_KEYS.projects, [project, ...existing]);
        resolve(project);
      }, 150);
    }),

  projectThumbUrl: (projectId: string) =>
    `data:image/svg+xml;utf8,${encodeURIComponent(
      `<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180"><rect width="100%" height="100%" fill="#18181b"/><text x="50%" y="50%" dominant-baseline="middle" text-anchor="middle" fill="#a1a1aa" font-family="sans-serif" font-size="14">Project ${projectId}</text></svg>`
    )}`,

  projectSourceUrl: (_projectId: string) => "",

  clipThumbUrl: (clipId: string, cacheBust?: string) =>
    `data:image/svg+xml;utf8,${encodeURIComponent(
      `<svg xmlns="http://www.w3.org/2000/svg" width="320" height="180"><rect width="100%" height="100%" fill="#09090b"/><text x="50%" y="50%" dominant-baseline="middle" text-anchor="middle" fill="#e4e4e7" font-family="sans-serif" font-size="13">Clip ${clipId}${cacheBust ? ` (${cacheBust})` : ""}</text></svg>`
    )}`,

  clipVideoUrl: (_clipId: string, _download = false, _cacheBust?: string) => "",

  downloadAllUrl: (_projectId: string) => "",
};

export function formatBytes(bytes: number): string {
  if (!bytes) return "0 B";
  const units = ["B", "KB", "MB", "GB"];
  let i = 0;
  let val = bytes;
  while (val >= 1024 && i < units.length - 1) {
    val /= 1024;
    i++;
  }
  return `${val.toFixed(i === 0 ? 0 : 1)} ${units[i]}`;
}

export function formatDuration(seconds: number): string {
  if (!seconds || seconds < 0) return "0:00";
  const mins = Math.floor(seconds / 60);
  const secs = Math.floor(seconds % 60);
  return `${mins}:${secs.toString().padStart(2, "0")}`;
}
