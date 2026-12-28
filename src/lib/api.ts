import type { 
  DocumentItem, SummaryData, QuizGenerateResponse, QuizQuestion, 
  QuizSubmitResponse, ChatMessage, DocumentContentResponse, UploadTicket
} from '../types';
import { getMemberId } from './auth';
import { supabase, isSupabaseConfigured } from './supabase';

const API_BASE = '/api';
const STORAGE_BUCKET = 'documents';

/** Versi online mewajibkan login; akun tamu bersama hanya ada saat development. */
export const isLoginRequired = import.meta.env.PROD && isSupabaseConfigured;

/**
 * Header identitas untuk backend. Dengan Supabase, identitas berasal dari access token yang
 * diverifikasi server; X-Member-Id hanya dipakai untuk mode development tanpa Supabase.
 */
async function getHeaders(extraHeaders: Record<string, string> = {}): Promise<HeadersInit> {
  if (isSupabaseConfigured) {
    const { data: { session } } = await supabase.auth.getSession();
    if (session) {
      return { Authorization: `Bearer ${session.access_token}`, ...extraHeaders };
    }
  }
  return { 'X-Member-Id': getMemberId(), ...extraHeaders };
}

async function readErrorDetail(res: Response, fallback: string): Promise<string> {
  const data: { detail?: unknown } = await res.json().catch(() => ({}));
  return typeof data.detail === 'string' ? data.detail : `${fallback}: HTTP ${res.status}`;
}

export async function fetchDocuments(): Promise<DocumentItem[]> {
  const res = await fetch(`${API_BASE}/documents`, {
    headers: await getHeaders(),
  });
  if (res.status === 401) {
    // Pengunjung yang belum login di versi online tidak memiliki dokumen
    return [];
  }
  if (!res.ok) {
    throw new Error(await readErrorDetail(res, 'Gagal memuat dokumen'));
  }
  const data = await res.json();
  return data.documents || [];
}

/**
 * Mengunggah materi. Di server dengan Supabase Storage berkas dikirim langsung dari browser
 * (body lewat Vercel dibatasi 4,5 MB); server lokal menerimanya lewat /documents/upload.
 */
export async function uploadDocument(file: File): Promise<DocumentItem> {
  const ticketRes = await fetch(`${API_BASE}/documents/upload-url`, {
    method: 'POST',
    headers: await getHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ filename: file.name, file_size_bytes: file.size }),
  });
  if (!ticketRes.ok) {
    throw new Error(await readErrorDetail(ticketRes, 'Upload gagal'));
  }
  const ticket: UploadTicket = await ticketRes.json();

  let res: Response;
  if (ticket.path && ticket.token) {
    const { error } = await supabase.storage
      .from(STORAGE_BUCKET)
      .uploadToSignedUrl(ticket.path, ticket.token, file);
    if (error) {
      throw new Error(`Upload gagal: ${error.message}`);
    }
    res = await fetch(`${API_BASE}/documents/process`, {
      method: 'POST',
      headers: await getHeaders({ 'Content-Type': 'application/json' }),
      body: JSON.stringify({ document_id: ticket.document_id, filename: file.name }),
    });
  } else {
    const formData = new FormData();
    formData.append('file', file);
    res = await fetch(`${API_BASE}/documents/upload`, {
      method: 'POST',
      headers: await getHeaders(),
      body: formData,
    });
  }

  if (!res.ok) {
    throw new Error(await readErrorDetail(res, 'Upload gagal'));
  }
  return await res.json();
}

export async function addYouTubeReference(url: string): Promise<DocumentItem> {
  const res = await fetch(`${API_BASE}/documents/youtube`, {
    method: 'POST',
    headers: await getHeaders({
      'Content-Type': 'application/json',
    }),
    body: JSON.stringify({ url }),
  });

  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || `Gagal memproses YouTube: HTTP ${res.status}`);
  }

  return await res.json();
}

export async function fetchDocumentContent(documentId: string): Promise<DocumentContentResponse> {
  const res = await fetch(`${API_BASE}/documents/${documentId}/content`, {
    headers: await getHeaders(),
  });

  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Gagal memuat konten materi.');
  }

  return await res.json();
}

export async function deleteDocument(documentId: string): Promise<void> {
  const res = await fetch(`${API_BASE}/documents/${documentId}`, {
    method: 'DELETE',
    headers: await getHeaders(),
  });
  if (!res.ok) {
    throw new Error('Gagal menghapus dokumen.');
  }
}

export async function fetchDocumentFile(documentId: string): Promise<Blob> {
  const res = await fetch(`${API_BASE}/documents/${documentId}/file`, {
    headers: await getHeaders(),
  });
  if (!res.ok) {
    const errorData = await res.json().catch(() => ({}));
    throw new Error(errorData.detail || 'Gagal memuat berkas PDF.');
  }
  return await res.blob();
}

export async function fetchChatHistory(documentId: string): Promise<ChatMessage[]> {
  const res = await fetch(`${API_BASE}/chat/history?document_id=${encodeURIComponent(documentId)}`, {
    headers: await getHeaders(),
  });
  if (!res.ok) {
    return [];
  }
  const data = await res.json();
  return data.map((item: any) => ({
    id: item.id,
    role: item.role,
    content: item.content,
    citations: item.citations || [],
    isStreaming: false,
  }));
}

export async function clearChatHistory(documentId: string): Promise<void> {
  await fetch(`${API_BASE}/chat/history?document_id=${encodeURIComponent(documentId)}`, {
    method: 'DELETE',
    headers: await getHeaders(),
  });
}

export async function sendChatStreaming(
  documentId: string,
  question: string,
  onToken: (token: string) => void,
  onDone: (citations: (number | string)[]) => void,
  onError: (errorMsg: string) => void
): Promise<void> {
  try {
    const res = await fetch(`${API_BASE}/chat`, {
      method: 'POST',
      headers: await getHeaders({
        'Content-Type': 'application/json',
      }),
      body: JSON.stringify({
        document_id: documentId,
        question: question,
      }),
    });

    if (!res.ok) {
      const err = await res.json().catch(() => ({}));
      onError(err.detail || `Server error: HTTP ${res.status}`);
      return;
    }

    const reader = res.body?.getReader();
    if (!reader) {
      onError('Respons stream tidak dapat dibaca.');
      return;
    }

    const decoder = new TextDecoder('utf-8');
    let buffer = '';
    let citations: (number | string)[] = [];

    while (true) {
      const { done, value } = await reader.read();
      if (done) break;

      buffer += decoder.decode(value, { stream: true });
      const lines = buffer.split('\n\n');
      buffer = lines.pop() || '';

      for (const line of lines) {
        if (line.startsWith('data: ')) {
          try {
            const json = JSON.parse(line.substring(6));
            if (json.error) {
              onError(json.error);
              return;
            }
            if (json.token) {
              onToken(json.token);
            }
            if (json.done && json.citations) {
              citations = json.citations;
            }
          } catch (e) {
            console.error('SSE JSON parse error', e);
          }
        }
      }
    }

    onDone(citations);
  } catch (err: unknown) {
    const message = err instanceof Error ? err.message : 'Koneksi ke backend terputus.';
    onError(message);
  }
}

export async function fetchExistingSummary(documentId: string): Promise<SummaryData | null> {
  try {
    const res = await fetch(`${API_BASE}/summary?document_id=${encodeURIComponent(documentId)}`, {
      method: 'GET',
      headers: await getHeaders(),
    });
    if (!res.ok) return null;
    const data = await res.json();
    return data || null;
  } catch {
    return null;
  }
}

export async function fetchSummary(
  documentId: string,
  topic?: string,
  forceRefresh: boolean = false
): Promise<SummaryData> {
  const res = await fetch(`${API_BASE}/summary`, {
    method: 'POST',
    headers: await getHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({ document_id: documentId, topic, force_refresh: forceRefresh }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Gagal memuat ringkasan.');
  }
  return await res.json();
}

export async function fetchQuiz(documentId: string, topic: string, numQuestions: number): Promise<QuizGenerateResponse> {
  const res = await fetch(`${API_BASE}/quiz/generate`, {
    method: 'POST',
    headers: await getHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({
      document_id: documentId,
      topic: topic,
      num_questions: numQuestions,
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Gagal membuat kuis.');
  }
  return await res.json();
}

export async function submitQuizAnswers(
  documentId: string,
  topic: string,
  answers: { question_id: number; user_answer: string | null }[],
  questions: QuizQuestion[]
): Promise<QuizSubmitResponse> {
  const res = await fetch(`${API_BASE}/quiz/submit`, {
    method: 'POST',
    headers: await getHeaders({ 'Content-Type': 'application/json' }),
    body: JSON.stringify({
      document_id: documentId,
      topic: topic,
      answers: answers,
      questions: questions,
    }),
  });
  if (!res.ok) {
    const err = await res.json().catch(() => ({}));
    throw new Error(err.detail || 'Gagal mengirim jawaban kuis.');
  }
  return await res.json();
}
