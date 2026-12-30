// Praveen Kumar Jayswal
'use client';

import React, { useEffect, useRef } from 'react';
import Link from 'next/link';
import gsap from 'gsap';
import { motion } from 'framer-motion';
import { HandHeart } from '@/components/ui/icons/hand-heart';
import { UserPlus } from '@/components/ui/icons/user-plus';
import { BrandIcon } from '@/components/ui/brand-icon';
import { COMMUNITY_LINKS } from '@/lib/constants/community-links';
import { useTranslations } from '@/lib/i18n';

const MotionLink = motion.create(Link);

const BUTTON =
  'inline-flex h-14 w-[min(320px,100%)] items-center justify-center rounded-full text-[13px] font-semibold uppercase tracking-[0.14em] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:ring-offset-4 focus-visible:ring-offset-[#FAF7F0]';

const QUIET =
  'inline-flex min-h-11 items-center gap-2 text-xs font-medium uppercase tracking-[0.14em] text-[#5B6B7F] transition-colors duration-200 hover:text-[#0A2540] focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-[#2563EB] focus-visible:ring-offset-4 focus-visible:ring-offset-[#FAF7F0]';

export default function Hero() {
  const { t } = useTranslations();
  const root = useRef<HTMLElement>(null);

  useEffect(() => {
    const ctx = gsap.context(() => {
      const reduced = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
      if (reduced) {
        gsap.from('[data-hero-fade]', { opacity: 0, duration: 0.18, stagger: 0.03 });
        return;
      }
      const tl = gsap.timeline({ defaults: { ease: 'expo.out' } });
      tl.from('[data-hero-line]', { yPercent: 110, duration: 0.8, stagger: 0.09 })
        .from('[data-hero-button]', { opacity: 0, y: 16, duration: 0.45, stagger: 0.07 }, 0.65)
        .from('[data-hero-link]', { opacity: 0, y: 8, duration: 0.4, stagger: 0.06 }, 0.85);
    }, root);
    return () => ctx.revert();
  }, []);

  return (
    <section
      ref={root}
      className="relative isolate grid min-h-[100svh] w-full place-items-center overflow-hidden bg-[#FAF7F0] px-6 py-16 text-[#0A2540]"
    >
      {/* Subtle golden sunrise arc — background art only */}
      <svg
        aria-hidden="true"
        className="pointer-events-none absolute left-1/2 top-[16%] -z-10 w-[min(920px,160vw)] -translate-x-1/2 opacity-70"
        viewBox="0 0 920 460"
        fill="none"
      >
        <path d="M20 440 A440 440 0 0 1 900 440" stroke="#C9A86A" strokeWidth="1.5" />
        <path
          d="M90 440 A370 370 0 0 1 830 440"
          stroke="#C9A86A"
          strokeOpacity="0.35"
          strokeWidth="1"
        />
      </svg>
      <div
        aria-hidden="true"
        className="pointer-events-none absolute left-1/2 top-[38%] -z-10 h-[420px] w-[min(720px,120vw)] -translate-x-1/2 rounded-full bg-[radial-gradient(ellipse_at_center,rgba(201,168,106,0.14),transparent_65%)]"
      />

      <div className="flex w-full max-w-3xl flex-col items-center text-center md:-translate-y-[2vh]">
        <h1
          data-hero-fade
          className="font-[family-name:var(--font-fraunces)] text-[clamp(56px,14vw,120px)] font-medium uppercase leading-[0.94] tracking-[-0.015em]"
        >
          <span className="block overflow-hidden pb-[0.06em]">
            <span data-hero-line className="block">
              {t('home.brandLine1')}
            </span>
          </span>
          <span className="block overflow-hidden pb-[0.06em]">
            <span data-hero-line className="block">
              Resume
            </span>
          </span>
          <span className="block overflow-hidden pb-[0.08em]">
            <span data-hero-line className="block">
              Hunter
            </span>
          </span>
        </h1>

        <div className="mt-12 flex w-full flex-col items-center gap-[14px] md:mt-16 md:flex-row md:justify-center">
          <motion.a
            data-hero-button
            data-hero-fade
            href="https://github.com/Praveen-kumar625/AURORA"
            target="_blank"
            rel="noopener noreferrer"
            whileHover={{ y: -2 }}
            whileTap={{ scale: 0.98 }}
            transition={{ duration: 0.18, ease: 'easeOut' }}
            className={`${BUTTON} border border-[rgba(10,37,64,0.18)] bg-white/55 text-[#0A2540] backdrop-blur`}
          >
            GitHub
          </motion.a>
          <MotionLink
            data-hero-button
            data-hero-fade
            href="/dashboard"
            whileHover={{ y: -2 }}
            whileTap={{ scale: 0.98 }}
            transition={{ duration: 0.18, ease: 'easeOut' }}
            className={`${BUTTON} bg-[#0A2540] text-[#FAF7F0] shadow-[0_18px_40px_-18px_rgba(10,37,64,0.45)]`}
          >
            {t('home.launchApp')}
          </MotionLink>
        </div>

        <div className="mt-10 flex flex-col items-center">
          <ul className="flex flex-wrap items-start justify-center gap-x-7">
            <li data-hero-link data-hero-fade className="flex flex-col items-center">
              <a
                href={COMMUNITY_LINKS.follow}
                target="_blank"
                rel="noopener noreferrer"
                className={QUIET}
              >
                <UserPlus aria-hidden="true" className="size-4 shrink-0" />
                {t('community.follow')}
              </a>
              <span className="-mt-1 text-[11px] font-medium uppercase tracking-[0.22em] text-[#0A2540]">
                Praveen Kumar Jayswal
              </span>
            </li>
            <li data-hero-link data-hero-fade>
              <a
                href={COMMUNITY_LINKS.sponsor}
                target="_blank"
                rel="noopener noreferrer"
                className={QUIET}
              >
                <HandHeart aria-hidden="true" className="size-4 shrink-0" />
                {t('community.sponsor')}
              </a>
            </li>
          </ul>
          <a
            data-hero-link
            data-hero-fade
            href={COMMUNITY_LINKS.discord}
            target="_blank"
            rel="noopener noreferrer"
            className={`${QUIET} mt-1`}
          >
            <BrandIcon name="discord" className="size-4 shrink-0" />
            {t('community.discord')}
          </a>
        </div>
      </div>
    </section>
  );
}
