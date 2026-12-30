"use client";

import { useCallback, useEffect, useState } from "react";
import { errorMessage, request } from "@/lib/api";

type Resource<T> = { data?: T; error?: string; loading: boolean };

export function useResource<T>(path: string) {
  const [resource, setResource] = useState<Resource<T>>({ loading: true });
  const [revision, setRevision] = useState(0);

  const refresh = useCallback(() => {
    setResource((previous) => ({ data: previous.data, loading: true }));
    setRevision((previous) => previous + 1);
  }, []);

  useEffect(() => {
    const controller = new AbortController();
    request<T>(path, { signal: controller.signal }).then(
      (data) => {
        if (!controller.signal.aborted) setResource({ data, loading: false });
      },
      (error: unknown) => {
        if (!controller.signal.aborted) setResource({ error: errorMessage(error), loading: false });
      },
    );
    return () => controller.abort();
  }, [path, revision]);

  return { ...resource, refresh };
}
