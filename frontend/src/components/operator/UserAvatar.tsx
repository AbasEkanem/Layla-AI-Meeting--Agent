"use client";

import { useState } from "react";
import styles from "./user-avatar.module.css";

/**
 * The signed-in operator's avatar: the Google profile `picture` as a round
 * image, falling back to the first initial of their name/email if there's no
 * picture or it fails to load. A plain <img> (not next/image) so no remote-host
 * allowlist is needed and the onError fallback is straightforward; Google
 * avatars want referrerPolicy="no-referrer" to serve cross-origin.
 */
export default function UserAvatar({
  src,
  name,
  email,
  size = 30,
}: {
  src?: string;
  name?: string;
  email: string;
  size?: number;
}) {
  const [failed, setFailed] = useState(false);
  const initial = (name || email).trim().charAt(0).toUpperCase() || "?";

  if (src && !failed) {
    return (
      // eslint-disable-next-line @next/next/no-img-element
      <img
        className={styles.img}
        src={src}
        alt=""
        width={size}
        height={size}
        referrerPolicy="no-referrer"
        onError={() => setFailed(true)}
      />
    );
  }
  return (
    <span className={styles.fallback} style={{ width: size, height: size }} aria-hidden>
      {initial}
    </span>
  );
}
