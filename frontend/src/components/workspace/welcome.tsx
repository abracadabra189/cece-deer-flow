"use client";

import useEmblaCarousel from "embla-carousel-react";
import { SparklesIcon } from "lucide-react";
import Image from "next/image";
import { useEffect, useRef, useState } from "react";

import { useI18n } from "@/core/i18n/hooks";
import { useFeaturedSkills } from "@/core/skills/hooks";
import type { FeaturedSkill } from "@/core/skills/type";
import { cn } from "@/lib/utils";

import { referenceToken } from "./mentions/inline-references";
import { SkillDescription } from "./skills/skill-description";

const assetRoot = "/images/cecemate-home";
const defaultAvatarAnimationDurationMs = 4042;
const defaultAvatarAnimationSrc = `${assetRoot}/cecemate-avatar.webp`;
const smallAvatarAnimationSrc = `${assetRoot}/cecemate-avatar-samll.apng`;
const PROMPT_ONLY_FEATURED_SKILL = "商机清单";
const VISIBLE_FEATURED_SKILLS = 3;
const featuredSkillBadgeDimensions: Record<
  string,
  { width: number; height: number }
> = {
  [`${assetRoot}/hot-skills/early-stage-project-weekly-badge.svg`]: {
    width: 43,
    height: 17,
  },
  [`${assetRoot}/hot-skills/business-opportunities-badge.svg`]: {
    width: 33,
    height: 17,
  },
  [`${assetRoot}/hot-skills/region-industry-monitor-badge.svg`]: {
    width: 33,
    height: 17,
  },
  [`${assetRoot}/hot-skills/enterprise-risk-scan-badge.svg`]: {
    width: 33,
    height: 17,
  },
};

function HiCeceMateTitle() {
  const [animationRevision, setAnimationRevision] = useState(0);
  const [animationReady, setAnimationReady] = useState(false);

  const replayAnimation = () => {
    setAnimationReady(false);
    setAnimationRevision((revision) => revision + 1);
  };

  return (
    <h1 aria-label="Hi, 我是 CeCeMate" onMouseEnter={replayAnimation}>
      <span className="home-greeting-title-art" aria-hidden="true">
        <Image
          src={`${assetRoot}/hicecemate.svg`}
          alt=""
          width={380}
          height={36}
          unoptimized
        />
        {animationRevision > 0 && (
          <Image
            key={animationRevision}
            className="home-greeting-title-animation"
            data-ready={animationReady ? "true" : undefined}
            src={`${assetRoot}/hicecemate.svg?shine=${animationRevision}`}
            alt=""
            width={380}
            height={36}
            onLoad={() => setAnimationReady(true)}
            unoptimized
          />
        )}
      </span>
    </h1>
  );
}

export function CeceMateAvatar({
  className,
  variant = "default",
}: {
  className?: string;
  variant?: "default" | "small";
}) {
  const [animationBlob, setAnimationBlob] = useState<Blob | null>(null);
  const [animationUrl, setAnimationUrl] = useState<string | null>(null);
  const [animationReady, setAnimationReady] = useState(false);
  const [initialPlayback, setInitialPlayback] = useState(false);
  const [previewing, setPreviewing] = useState(false);
  const sourceAnimationUrl =
    variant === "small" ? smallAvatarAnimationSrc : defaultAvatarAnimationSrc;
  const animationVisible =
    animationUrl !== null && (initialPlayback || previewing);
  const staticVisible = !animationVisible || !animationReady;

  useEffect(() => {
    const controller = new AbortController();
    let active = true;

    void fetch(sourceAnimationUrl, {
      cache: "force-cache",
      signal: controller.signal,
    })
      .then((response) => {
        if (!response.ok) throw new Error("Unable to preload avatar animation");
        return response.blob();
      })
      .then((blob) => {
        if (!active) return;
        setAnimationBlob(blob);
        if (variant === "default") {
          setAnimationReady(false);
          setInitialPlayback(true);
          setAnimationUrl(URL.createObjectURL(blob));
        }
      })
      .catch(() => undefined);

    return () => {
      active = false;
      controller.abort();
    };
  }, [sourceAnimationUrl, variant]);

  useEffect(() => {
    if (!animationUrl?.startsWith("blob:")) return;
    return () => URL.revokeObjectURL(animationUrl);
  }, [animationUrl]);

  useEffect(() => {
    if (variant !== "default" || !initialPlayback || !animationReady) return;
    const timer = window.setTimeout(
      () => setInitialPlayback(false),
      defaultAvatarAnimationDurationMs,
    );
    return () => window.clearTimeout(timer);
  }, [animationReady, initialPlayback, variant]);

  const showPreview = () => {
    setPreviewing(true);
    if (!animationBlob || (variant === "default" && initialPlayback)) return;
    setAnimationReady(false);
    setAnimationUrl(URL.createObjectURL(animationBlob));
  };
  const hidePreview = () => {
    setPreviewing(false);
  };

  return (
    <span
      aria-hidden="true"
      className={cn(
        "cecemate-avatar",
        variant === "small" && "cecemate-avatar-small",
        className,
      )}
      onMouseEnter={showPreview}
      onMouseLeave={hidePreview}
    >
      {staticVisible && <span className="cecemate-avatar-static" />}
      {animationVisible && animationUrl && (
        <Image
          alt=""
          aria-hidden="true"
          className="cecemate-avatar-animation"
          data-visible={animationReady ? "true" : undefined}
          fill
          onError={() => {
            setAnimationReady(false);
            setInitialPlayback(false);
            setPreviewing(false);
          }}
          onLoad={() => setAnimationReady(true)}
          sizes={variant === "small" ? "140px" : "120px"}
          src={animationUrl}
          unoptimized
        />
      )}
    </span>
  );
}

export function Welcome({ skillMode = false }: { skillMode?: boolean }) {
  const { t } = useI18n();
  if (skillMode)
    return (
      <div className="mx-auto flex flex-col items-center px-6 pt-7 text-center">
        <span className="mb-4 flex size-11 items-center justify-center rounded-2xl bg-linear-to-br from-[#2563eb] to-[#7b5cff] text-white shadow-[0_10px_26px_rgb(64_91_238_/_0.24)]">
          <SparklesIcon className="size-5" />
        </span>
        <div className="max-w-full text-2xl font-bold tracking-tight text-[#26324a]">
          技能任务
        </div>
        <div className="mt-2 max-w-full text-sm leading-6 text-[#738099]">
          <p>{t.welcome.createYourOwnSkillDescription}</p>
        </div>
      </div>
    );
  return (
    <header className="home-greeting">
      <CeceMateAvatar className="home-avatar" />
      <div>
        <HiCeceMateTitle />
        <p>融合全域产业数据，AI深度解答，生成专业报告，让复杂决策有据可依</p>
      </div>
    </header>
  );
}

export function WelcomeExamples({
  onStartTask,
}: {
  onStartTask: (prompt: string) => void | Promise<void>;
}) {
  const { featuredSkills, isLoading, error } = useFeaturedSkills();
  const [starting, setStarting] = useState(false);
  const [firstIndex, setFirstIndex] = useState(0);
  const endIndex = firstIndex + VISIBLE_FEATURED_SKILLS;
  const canSlide = featuredSkills.length > VISIBLE_FEATURED_SKILLS;
  const [viewportRef, carousel] = useEmblaCarousel({
    align: "start",
    loop: false,
    slidesToScroll: 1,
    breakpoints: {
      "(max-width: 767px)": { axis: "y" },
      "(prefers-reduced-motion: reduce)": { duration: 0 },
    },
  });

  useEffect(() => {
    if (!carousel) return;
    const syncIndex = () => setFirstIndex(carousel.selectedScrollSnap());
    syncIndex();
    carousel.on("select", syncIndex).on("reInit", syncIndex);
    return () => {
      carousel.off("select", syncIndex).off("reInit", syncIndex);
    };
  }, [carousel]);

  async function start(skill: FeaturedSkill) {
    if (starting) return;
    setStarting(true);
    try {
      const prompt = skill.prompt.trim();
      const text =
        skill.name.trim() === PROMPT_ONLY_FEATURED_SKILL
          ? prompt
          : `${referenceToken(
              "skill",
              skill.skill_name.trim() || skill.name,
              skill.name,
            )}${prompt ? ` ${prompt}` : ""}`;
      await onStartTask(text);
    } catch {
      // Keep the cards available when a host callback rejects.
    } finally {
      setStarting(false);
    }
  }
  if (isLoading || error || featuredSkills.length === 0) return null;
  return (
    <div className="home-featured-skills">
      <div
        className="home-examples"
        ref={canSlide ? viewportRef : undefined}
        data-carousel={canSlide || undefined}
      >
        <div className="home-examples-track">
          {featuredSkills.map((skill, index) => {
            const visible =
              !canSlide || (index >= firstIndex && index < endIndex);
            return (
              <div
                className="home-examples-slide"
                inert={!visible}
                key={skill.name}
              >
                <FeaturedSkillCard
                  disabled={starting}
                  onStart={() => void start(skill)}
                  skill={skill}
                  visible={visible}
                />
              </div>
            );
          })}
        </div>
      </div>
      {canSlide && (
        <div className="home-examples-controls">
          <button
            aria-label="上一个热门技能"
            disabled={firstIndex === 0}
            onClick={() => carousel?.scrollPrev()}
            type="button"
          />
          <button
            aria-label="下一个热门技能"
            disabled={endIndex >= featuredSkills.length}
            onClick={() => carousel?.scrollNext()}
            type="button"
          />
        </div>
      )}
    </div>
  );
}

function FeaturedSkillCard({
  disabled,
  onStart,
  skill,
  visible,
}: {
  disabled: boolean;
  onStart: () => void;
  skill: FeaturedSkill;
  visible: boolean;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [previewing, setPreviewing] = useState(false);
  const badgeDimensions = skill.badge_icon_path
    ? (featuredSkillBadgeDimensions[skill.badge_icon_path] ?? {
        width: 48,
        height: 18,
      })
    : null;
  const showPreview = () => {
    if (!skill.hover_video_path) return;
    setPreviewing(true);
    void videoRef.current?.play().catch(() => undefined);
  };
  const hidePreview = () => {
    setPreviewing(false);
    if (!videoRef.current) return;
    videoRef.current.pause();
    videoRef.current.currentTime = 0;
  };

  return (
    <button
      disabled={disabled}
      onClick={onStart}
      onMouseEnter={showPreview}
      onMouseLeave={hidePreview}
      type="button"
    >
      <span className="home-card-media" aria-hidden="true">
        <span
          className="home-card-static"
          style={{ backgroundImage: `url(${skill.background_image_path})` }}
        />
        {visible && skill.hover_video_path && (
          <video
            className="home-card-video"
            data-visible={previewing ? "true" : undefined}
            loop
            muted
            playsInline
            preload="auto"
            ref={videoRef}
            src={skill.hover_video_path}
          />
        )}
      </span>
      <div>
        <strong>
          <span>{skill.name}</span>
          {skill.badge_icon_path && badgeDimensions && (
            <Image
              alt=""
              aria-hidden="true"
              className="home-card-badge"
              height={badgeDimensions.height}
              src={skill.badge_icon_path}
              unoptimized
              width={badgeDimensions.width}
            />
          )}
        </strong>
        {skill.description && (
          <SkillDescription className="home-card-description">
            {skill.description}
          </SkillDescription>
        )}
      </div>
    </button>
  );
}
