"use client";

import { SparklesIcon } from "lucide-react";
import Image from "next/image";
import { useRef, useState } from "react";

import { useI18n } from "@/core/i18n/hooks";
import { useFeaturedSkills } from "@/core/skills/hooks";
import type { FeaturedSkill } from "@/core/skills/type";

const assetRoot = "/images/cecemate-home";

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
      <span className="home-avatar" aria-hidden="true" />
      <div>
        <h1 aria-label="Hi, 我是 CeCeMate">
          <Image
            src={`${assetRoot}/greeting-hi-im.svg`}
            alt=""
            aria-hidden="true"
            width={129}
            height={32}
          />
          <Image
            src={`${assetRoot}/greeting-cecemate.svg`}
            alt=""
            aria-hidden="true"
            width={190}
            height={32}
          />
        </h1>
        <p>融合全域产业数据，AI深度解答，生成专业报告，让复杂决策有据可依</p>
      </div>
    </header>
  );
}

export function WelcomeExamples({
  onStartTask,
}: {
  onStartTask: (prompt: string, skillName: string) => Promise<void>;
}) {
  const { featuredSkills, isLoading, error } = useFeaturedSkills();
  const [starting, setStarting] = useState(false);
  async function start(skill: FeaturedSkill) {
    if (starting) return;
    setStarting(true);
    try {
      await onStartTask(skill.prompt, skill.skill_name);
    } catch {
      setStarting(false);
    }
  }
  if (isLoading || error || featuredSkills.length === 0) return null;
  return (
    <div className="home-examples">
      {featuredSkills.slice(0, 3).map((skill) => (
        <FeaturedSkillCard
          disabled={starting}
          key={skill.name}
          onStart={() => void start(skill)}
          skill={skill}
        />
      ))}
    </div>
  );
}

function FeaturedSkillCard({
  disabled,
  onStart,
  skill,
}: {
  disabled: boolean;
  onStart: () => void;
  skill: FeaturedSkill;
}) {
  const videoRef = useRef<HTMLVideoElement>(null);
  const [previewing, setPreviewing] = useState(false);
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
        {skill.hover_video_path && (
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
          {skill.badge_icon_path && (
            <Image
              alt=""
              aria-hidden="true"
              className="home-card-badge"
              height={18}
              src={skill.badge_icon_path}
              unoptimized
              width={48}
            />
          )}
        </strong>
        <p>{skill.description}</p>
      </div>
    </button>
  );
}
