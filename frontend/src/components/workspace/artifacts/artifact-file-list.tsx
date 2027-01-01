import { useQuery } from "@tanstack/react-query";
import {
  ChevronRightIcon,
  DownloadIcon,
  LoaderIcon,
  PackageIcon,
} from "lucide-react";
import { useCallback, useState } from "react";
import { toast } from "sonner";

import { Button } from "@/components/ui/button";
import { Card, CardAction, CardHeader } from "@/components/ui/card";
import {
  ArtifactRequestError,
  downloadArtifactArchive,
  getArtifactArchiveManifest,
  MAX_ARTIFACT_ARCHIVE_FILES,
} from "@/core/artifacts/api";
import { useAuth } from "@/core/auth/AuthProvider";
import { useI18n } from "@/core/i18n/hooks";
import { installSkill, SkillRequestError } from "@/core/skills/api";
import { isStaticWebsiteOnly } from "@/core/static-mode";
import {
  getFileExtensionDisplayName,
  getFileIcon,
  getFileName,
} from "@/core/utils/files";
import { cn } from "@/lib/utils";

import { ArtifactDownloadButton } from "./artifact-download-button";
import { useArtifacts } from "./context";

export function ArtifactFileList({
  archiveDownloadsEnabled = true,
  className,
  files,
  runId,
  threadId,
}: {
  archiveDownloadsEnabled?: boolean;
  className?: string;
  files: string[];
  runId?: string;
  threadId: string;
}) {
  const { t } = useI18n();
  const { user } = useAuth();
  const isAdmin = user?.system_role === "admin";
  const { select: selectArtifact, setOpen } = useArtifacts();
  const [downloadingArchive, setDownloadingArchive] = useState(false);
  const [installingFile, setInstallingFile] = useState<string | null>(null);
  const staticWebsiteOnly = isStaticWebsiteOnly();
  const { data: archiveManifest } = useQuery({
    queryKey: ["artifact-archive-manifest", threadId, runId],
    queryFn: () => getArtifactArchiveManifest({ threadId, runId: runId! }),
    enabled:
      archiveDownloadsEnabled && runId !== undefined && !staticWebsiteOnly,
    retry: false,
    staleTime: Infinity,
  });
  const archiveCount = archiveManifest?.fileCount;

  const handleClick = useCallback(
    (filepath: string) => {
      selectArtifact(filepath);
      setOpen(true);
    },
    [selectArtifact, setOpen],
  );

  const handleDownloadArchive = useCallback(async () => {
    if (!runId || downloadingArchive) return;

    setDownloadingArchive(true);
    let objectUrl: string | undefined;
    try {
      const { blob, filename } = await downloadArtifactArchive({
        threadId,
        runId,
      });
      objectUrl = URL.createObjectURL(blob);
      const link = document.createElement("a");
      link.href = objectUrl;
      link.download = filename;
      document.body.append(link);
      link.click();
      link.remove();
    } catch (error) {
      console.error("Failed to download artifact archive:", error);
      toast.error(
        error instanceof ArtifactRequestError
          ? error.message
          : t.artifactArchive.downloadFailed,
      );
    } finally {
      if (objectUrl) URL.revokeObjectURL(objectUrl);
      setDownloadingArchive(false);
    }
  }, [downloadingArchive, runId, t, threadId]);

  const handleInstallSkill = useCallback(
    async (event: React.MouseEvent, filepath: string) => {
      event.stopPropagation();
      event.preventDefault();
      if (installingFile) return;

      setInstallingFile(filepath);
      try {
        const result = await installSkill({
          thread_id: threadId,
          path: filepath,
        });
        if (result.success) {
          toast.success(result.message);
        } else {
          toast.error(result.message ?? "Failed to install skill");
        }
      } catch (error) {
        console.error("Failed to install skill:", error);
        toast.error(
          error instanceof SkillRequestError && error.isAdminRequired
            ? t.settings.skills.installAdminRequired
            : "Failed to install skill",
        );
      } finally {
        setInstallingFile(null);
      }
    },
    [installingFile, t.settings.skills.installAdminRequired, threadId],
  );

  const canDownloadArchive =
    archiveDownloadsEnabled &&
    archiveCount !== undefined &&
    archiveCount > 1 &&
    archiveCount <= MAX_ARTIFACT_ARCHIVE_FILES &&
    !staticWebsiteOnly;

  return (
    <div className={cn("flex w-full flex-col gap-4", className)}>
      {canDownloadArchive && (
        <div className="flex flex-col items-start gap-1">
          <Button
            variant="outline"
            disabled={downloadingArchive}
            onClick={handleDownloadArchive}
          >
            {downloadingArchive ? (
              <LoaderIcon className="size-4 animate-spin" />
            ) : (
              <DownloadIcon className="size-4" />
            )}
            {t.artifactArchive.downloadCurrent(archiveCount)}
          </Button>
          <p className="text-muted-foreground text-xs">
            {t.artifactArchive.currentVersionNotice}
          </p>
        </div>
      )}
      <ul className="flex w-full flex-col gap-4">
        {files.map((file) => (
          <Card
            key={file}
            data-testid="result-artifact-row"
            className="group border-border bg-card hover:border-ring/50 hover:bg-accent/50 relative flex-row items-center gap-3 rounded-lg p-0 shadow-none transition-colors"
          >
            <CardHeader className="relative flex min-w-0 flex-1 flex-row items-center gap-3 p-3">
              <button
                type="button"
                className="flex min-w-0 flex-1 cursor-pointer items-center gap-3 rounded-lg text-left after:absolute after:inset-0 after:rounded-lg focus-visible:outline-none focus-visible:after:ring-2 focus-visible:after:ring-blue-400"
                aria-label={
                  getFileName(file) + " " + getFileExtensionDisplayName(file)
                }
                onClick={() => handleClick(file)}
              >
                <span className="bg-secondary text-foreground flex size-9 shrink-0 items-center justify-center rounded-md [&_svg]:size-5">
                  {getFileIcon(file)}
                </span>
                <span className="min-w-0 flex-1">
                  <span className="block truncate text-sm font-semibold">
                    {getFileName(file)}
                  </span>
                  <span className="text-muted-foreground mt-0.5 block truncate text-xs">
                    {getFileExtensionDisplayName(file)}
                  </span>
                </span>
              </button>
              <CardAction className="relative flex shrink-0 items-center gap-1 self-center">
                {file.endsWith(".skill") && isAdmin && (
                  <Button
                    aria-label={t.common.install}
                    size="icon-sm"
                    variant="ghost"
                    disabled={installingFile === file}
                    onClick={(event) => void handleInstallSkill(event, file)}
                  >
                    {installingFile === file ? (
                      <LoaderIcon className="size-4 animate-spin" />
                    ) : (
                      <PackageIcon className="size-4" />
                    )}
                    {t.common.install}
                  </Button>
                )}
                <ArtifactDownloadButton
                  filepath={file}
                  threadId={threadId}
                  compact
                />
              </CardAction>
              <ChevronRightIcon className="text-muted-foreground pointer-events-none size-4 shrink-0 transition-transform group-hover:translate-x-0.5" />
            </CardHeader>
          </Card>
        ))}
      </ul>
    </div>
  );
}
