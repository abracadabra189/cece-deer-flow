"use client";

import Image from "next/image";
import { useRouter } from "next/navigation";
import { useEffect, useMemo, useState } from "react";

import {
  Dialog,
  DialogClose,
  DialogContent,
  DialogDescription,
  DialogHeader,
  DialogTitle,
} from "@/components/ui/dialog";
import {
  ResizableHandle,
  ResizablePanel,
  ResizablePanelGroup,
} from "@/components/ui/resizable";
import {
  Tooltip,
  TooltipContent,
  TooltipTrigger,
} from "@/components/ui/tooltip";
import { useAuth } from "@/core/auth/AuthProvider";
import { useSkills } from "@/core/skills/hooks";
import type {
  Skill,
  SkillCatalogCategory,
  SkillReferenceCase,
} from "@/core/skills/type";
import { isSkillVisible, skillDisplayName } from "@/core/skills/visibility";
import {
  buildComposerDraftKey,
  getSessionComposerDraftStorage,
  writeComposerDraft,
  type ComposerDraftArtifactReference,
} from "@/core/threads/composer-draft";
import { getFileName } from "@/core/utils/files";

import { ArtifactsProvider } from "../artifacts";
import { CeceMateArtifactPanel } from "../artifacts/cecemate-artifact-panel";
import { ComposerAttachmentPreview } from "../artifacts/composer-attachment-preview";
import {
  COMPOSER_ATTACHMENT_PREVIEW_EVENT,
  requestComposerAttachmentPreview,
  type ComposerAttachmentPreview as ComposerAttachmentPreviewData,
} from "../artifacts/composer-attachment-preview-event";
import {
  ComposerAssetIcon,
  composerFileIcon,
} from "../cecemate/composer-assets";
import { referenceToken } from "../mentions/inline-references";
import { WorkspaceSidebarTrigger } from "../workspace-sidebar-trigger";

const ASSET_ROOT = "/images/cecemate-home";
const SKILL_REFERENCE_PREVIEW_THREAD_ID = "skill-reference-preview";

type CatalogFilter = "all" | SkillCatalogCategory;

const catalogFilters: Array<{
  value: CatalogFilter;
  label: string;
  icon: string;
}> = [
  { value: "all", label: "全部", icon: "skills-tab-all.svg" },
  {
    value: "business_scenario",
    label: "业务场景",
    icon: "skills-tab-business.svg",
  },
  {
    value: "general_tool",
    label: "通用工具",
    icon: "skills-tab-general.svg",
  },
];

function catalogIcon(name: string) {
  return {
    WebkitMaskImage: `url(${ASSET_ROOT}/${name})`,
    maskImage: `url(${ASSET_ROOT}/${name})`,
  };
}

function nonEmptyOr(value: string | null | undefined, fallback: string) {
  const trimmed = value?.trim();
  if (trimmed) return trimmed;
  return fallback;
}

function skillDescription(skill: Skill) {
  return nonEmptyOr(skill.display_description, skill.description);
}

function SkillCard({
  skill,
  onSelect,
  onUse,
}: {
  skill: Skill;
  onSelect: (skill: Skill) => void;
  onUse: (skill: Skill) => void;
}) {
  const iconPath = nonEmptyOr(
    skill.icon_path,
    `${ASSET_ROOT}/skill-card-default.svg`,
  );
  const canOpenDetails = skill.catalog_category !== "general_tool";
  const description = skillDescription(skill);
  const content = (
    <>
      <Image
        alt=""
        aria-hidden="true"
        className="cecemate-skill-card-icon"
        height={44}
        src={iconPath}
        unoptimized
        width={44}
      />
      <span className="cecemate-skill-card-copy">
        <strong>{skillDisplayName(skill)}</strong>
        <Tooltip>
          <TooltipTrigger asChild>
            <span className="cecemate-skill-card-description">
              {description}
            </span>
          </TooltipTrigger>
          <TooltipContent
            className="home-nav-tooltip cecemate-skill-description-tooltip"
            side="bottom"
            sideOffset={8}
          >
            {description}
          </TooltipContent>
        </Tooltip>
      </span>
    </>
  );

  return (
    <article
      className="cecemate-skill-card"
      data-interactive={canOpenDetails ? "true" : undefined}
    >
      {canOpenDetails ? (
        <button
          className="cecemate-skill-card-main"
          onClick={() => onSelect(skill)}
          type="button"
        >
          {content}
        </button>
      ) : (
        <div className="cecemate-skill-card-main">{content}</div>
      )}
      <button
        className="cecemate-skill-use"
        onClick={() => onUse(skill)}
        type="button"
      >
        使用
      </button>
    </article>
  );
}

function referencePreviewFilename(reference: SkillReferenceCase) {
  const imageName = getFileName(reference.preview_image_path.trim());
  return nonEmptyOr(
    reference.artifact_name,
    imageName ? imageName : `${reference.title}.png`,
  );
}

function ReferenceCase({ reference }: { reference: SkillReferenceCase }) {
  const previewUrl = reference.preview_image_path.trim();
  const openPreview = () => {
    if (!previewUrl) return;
    requestComposerAttachmentPreview({
      id: `skill-reference:${previewUrl}`,
      threadId: SKILL_REFERENCE_PREVIEW_THREAD_ID,
      filename: referencePreviewFilename(reference),
      url: previewUrl,
      mediaType: "image/png",
    });
  };

  return (
    <div className="cecemate-skill-reference-case">
      <div className="cecemate-skill-reference-title">
        <span
          aria-hidden="true"
          className="cecemate-skills-section-icon"
          style={catalogIcon("skills-reference.svg")}
        />
        <strong>参考案例</strong>
        {reference.artifact_name && (
          <>
            <span
              aria-hidden="true"
              className="cecemate-skill-reference-divider"
            />
            <span className="cecemate-skill-reference-file">
              <ComposerAssetIcon
                name={composerFileIcon(reference.artifact_name)}
                size={16}
              />
              {reference.artifact_name}
            </span>
          </>
        )}
      </div>
      {reference.preview_image_path && (
        <button
          aria-label={`预览参考案例：${reference.title}`}
          className="cecemate-skill-reference-preview"
          onClick={openPreview}
          type="button"
        >
          <Image
            alt={`${reference.title}预览`}
            height={360}
            src={reference.preview_image_path}
            unoptimized
            width={560}
          />
        </button>
      )}
    </div>
  );
}

function CeceMateSkillsPageContent() {
  const router = useRouter();
  const { user } = useAuth();
  const { skills, isLoading, error, refetch } = useSkills();
  const [filter, setFilter] = useState<CatalogFilter>("all");
  const [selected, setSelected] = useState<Skill | null>(null);
  const [referencePreviews, setReferencePreviews] = useState<
    ComposerAttachmentPreviewData[]
  >([]);
  const [activeReferencePreviewId, setActiveReferencePreviewId] = useState<
    string | null
  >(null);
  const activeReferencePreview = useMemo(
    () =>
      referencePreviews.find(
        (preview) => preview.id === activeReferencePreviewId,
      ) ?? null,
    [activeReferencePreviewId, referencePreviews],
  );

  useEffect(() => {
    const handleReferencePreview = (event: Event) => {
      const preview = (event as CustomEvent<ComposerAttachmentPreviewData>)
        .detail;
      if (preview?.threadId !== SKILL_REFERENCE_PREVIEW_THREAD_ID) return;

      setReferencePreviews((current) => {
        const index = current.findIndex((item) => item.id === preview.id);
        if (index < 0) return [...current, preview];
        const next = [...current];
        next[index] = preview;
        return next;
      });
      setActiveReferencePreviewId(preview.id);
      setSelected(null);
    };

    window.addEventListener(
      COMPOSER_ATTACHMENT_PREVIEW_EVENT,
      handleReferencePreview,
    );
    return () => {
      window.removeEventListener(
        COMPOSER_ATTACHMENT_PREVIEW_EVENT,
        handleReferencePreview,
      );
    };
  }, []);
  const catalogSkills = useMemo(
    () =>
      skills.filter(
        (skill) =>
          skill.enabled &&
          skill.category !== "integrations" &&
          isSkillVisible(skill),
      ),
    [skills],
  );
  const counts = useMemo(
    () => ({
      all: catalogSkills.length,
      business_scenario: catalogSkills.filter(
        (skill) => skill.catalog_category === "business_scenario",
      ).length,
      general_tool: catalogSkills.filter(
        (skill) => skill.catalog_category === "general_tool",
      ).length,
    }),
    [catalogSkills],
  );
  const visibleSkills = useMemo(
    () =>
      filter === "all"
        ? catalogSkills
        : catalogSkills.filter((skill) => skill.catalog_category === filter),
    [catalogSkills, filter],
  );

  const startSkill = (
    skill: Skill,
    prompt?: string | null,
    includeReferences = false,
  ) => {
    const artifactReferences: ComposerDraftArtifactReference[] =
      includeReferences
        ? (skill.starter_references ?? []).map((reference, index) => ({
            id: nonEmptyOr(
              reference.id,
              `skill:${skill.name}:reference:${index + 1}`,
            ),
            label: reference.name,
            path: reference.path,
          }))
        : [];
    const skillToken = referenceToken(
      "skill",
      skill.name,
      skillDisplayName(skill),
    );
    const text = `${skillToken}${prompt?.trim() ? ` ${prompt.trim()}` : ""}`;
    writeComposerDraft(
      getSessionComposerDraftStorage(),
      buildComposerDraftKey({
        userId: user?.id ?? "anonymous",
        threadId: "new",
      }),
      {
        text,
        skillName: null,
        artifactReferences,
      },
    );
    router.push("/workspace/chats/new");
  };

  const useSkill = (skill: Skill) => {
    writeComposerDraft(
      getSessionComposerDraftStorage(),
      buildComposerDraftKey({
        userId: user?.id ?? "anonymous",
        threadId: "new",
      }),
      {
        text: `${referenceToken(
          "skill",
          skill.name,
          skillDisplayName(skill),
        )} `,
        skillName: null,
        artifactReferences: [],
      },
    );
    router.push("/workspace/chats/new");
  };

  const skillsPage = (
    <main className="cecemate-skills-page">
      <header className="cecemate-skills-header">
        <WorkspaceSidebarTrigger ceceMate />
        <h1>技能</h1>
      </header>

      <div className="cecemate-skills-content">
        <nav aria-label="技能分类" className="cecemate-skills-tabs">
          {catalogFilters.map((item) => (
            <button
              aria-pressed={item.value === filter}
              data-active={item.value === filter ? "true" : undefined}
              key={item.value}
              onClick={() => setFilter(item.value)}
              type="button"
            >
              <span
                aria-hidden="true"
                className="cecemate-skills-tab-icon"
                style={catalogIcon(item.icon)}
              />
              {item.label} {counts[item.value]}
            </button>
          ))}
        </nav>

        {isLoading ? (
          <p className="cecemate-skills-state">正在读取技能…</p>
        ) : error ? (
          <div className="cecemate-skills-state" role="alert">
            <p>技能列表暂时无法读取。</p>
            <button onClick={() => void refetch()} type="button">
              重试
            </button>
          </div>
        ) : visibleSkills.length === 0 ? (
          <p className="cecemate-skills-state">暂无该分类技能</p>
        ) : (
          <section aria-label="技能列表" className="cecemate-skills-grid">
            {visibleSkills.map((skill) => (
              <SkillCard
                key={skill.name}
                skill={skill}
                onSelect={setSelected}
                onUse={useSkill}
              />
            ))}
          </section>
        )}
      </div>

      <Dialog
        open={selected !== null}
        onOpenChange={(open) => !open && setSelected(null)}
      >
        <DialogContent
          className="cecemate-skill-dialog"
          showCloseButton={false}
        >
          {selected && (
            <>
              <DialogClose className="cecemate-skill-dialog-close">
                <span
                  aria-hidden="true"
                  style={catalogIcon("skills-dialog-close.svg")}
                />
                <span className="sr-only">关闭</span>
              </DialogClose>
              <DialogHeader className="cecemate-skill-dialog-header">
                <Image
                  alt=""
                  aria-hidden="true"
                  height={44}
                  src={nonEmptyOr(
                    selected.icon_path,
                    `${ASSET_ROOT}/skill-card-default.svg`,
                  )}
                  unoptimized
                  width={44}
                />
                <div>
                  <DialogTitle>{skillDisplayName(selected)}</DialogTitle>
                  <DialogDescription>
                    {skillDescription(selected)}
                  </DialogDescription>
                </div>
              </DialogHeader>

              {(selected.example_queries?.length ?? 0) > 0 && (
                <section className="cecemate-skill-examples">
                  <h2>
                    <span
                      aria-hidden="true"
                      className="cecemate-skills-section-icon"
                      style={catalogIcon("skills-example.svg")}
                    />
                    使用示例
                  </h2>
                  <div>
                    {selected.example_queries!.map((query) => (
                      <button
                        key={query}
                        onClick={() => startSkill(selected, query)}
                        type="button"
                      >
                        <span>{query}</span>
                        <span
                          aria-hidden="true"
                          className="cecemate-skill-example-arrow"
                          style={catalogIcon("skills-example-arrow.svg")}
                        />
                      </button>
                    ))}
                  </div>
                </section>
              )}

              {selected.reference_cases?.[0] && (
                <ReferenceCase reference={selected.reference_cases[0]} />
              )}

              <button
                className="cecemate-skill-create-same"
                onClick={() =>
                  startSkill(selected, selected.starter_prompt, true)
                }
                type="button"
              >
                <span
                  aria-hidden="true"
                  style={catalogIcon("skills-create-same.svg")}
                />
                制作同款
              </button>
            </>
          )}
        </DialogContent>
      </Dialog>
    </main>
  );

  if (!activeReferencePreview) return skillsPage;

  return (
    <ResizablePanelGroup
      className="cecemate-skills-preview-panel-group"
      orientation="horizontal"
    >
      <ResizablePanel
        className="min-h-0 min-w-0"
        defaultSize="64%"
        minSize="36%"
      >
        {skillsPage}
      </ResizablePanel>
      <ResizableHandle className="cecemate-chat-panel-gap" withHandle />
      <ResizablePanel
        className="min-h-0 min-w-0"
        defaultSize="36%"
        minSize="24%"
      >
        <aside className="cecemate-artifact-surface size-full min-h-0 min-w-0 overflow-hidden">
          <CeceMateArtifactPanel
            artifacts={[]}
            composerPreview={activeReferencePreview}
            composerPreviews={referencePreviews}
            onCloseComposerPreview={(id) => {
              const remaining = referencePreviews.filter(
                (preview) => preview.id !== id,
              );
              setReferencePreviews(remaining);
              if (activeReferencePreviewId === id) {
                setActiveReferencePreviewId(remaining.at(-1)?.id ?? null);
              }
            }}
            onSelectComposerPreview={setActiveReferencePreviewId}
            onClose={() => {
              setReferencePreviews([]);
              setActiveReferencePreviewId(null);
            }}
            renderDetail={(id) => {
              const preview = referencePreviews.find((item) => item.id === id);
              return preview ? (
                <ComposerAttachmentPreview preview={preview} />
              ) : null;
            }}
            selectedArtifact={null}
            threadId={SKILL_REFERENCE_PREVIEW_THREAD_ID}
          />
        </aside>
      </ResizablePanel>
    </ResizablePanelGroup>
  );
}

export function CeceMateSkillsPage() {
  return (
    <ArtifactsProvider>
      <CeceMateSkillsPageContent />
    </ArtifactsProvider>
  );
}
