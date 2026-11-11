"use client";

import { useEffect, useState } from 'react';

export interface JudgeLanguage { id: string; name: string; extension: string; mode: string }

export function useJudgeLanguages() {
  const [languages, setLanguages] = useState<JudgeLanguage[]>([]);
  const [error, setError] = useState('');
  useEffect(() => {
    const controller = new AbortController();
    fetch('/api/testgen/v1/judge/languages', { signal: controller.signal })
      .then(async response => {
        if (!response.ok) throw new Error('Không tải được ngôn ngữ máy chấm');
        setLanguages(await response.json() as JudgeLanguage[]);
      }).catch(reason => { if (!controller.signal.aborted) setError(String(reason)); });
    return () => controller.abort();
  }, []);
  return { languages, error };
}
