import {useEffect, useState, type RefObject} from 'react';
import type {SquareComment, SquarePost} from '../../lib/api';
import type {AppCtx} from '../../lib/app';
import {useI18n} from '../../i18n';
import {Bubble} from '../../components/Bubble';
import {PictureGrid, PicturePicker} from '../../components/Pictures';
import {MAX_POST_PICTURES, uploadPicture} from '../../lib/pictures';
import {VideoPicker, VideoPlayer} from '../../components/Videos';
import {uploadVideo, type VideoProgress} from '../../lib/videos';
import {stamp} from './SquareView';

const MAX_TAGS = 3;
type Open = {id: number; kind: 'comments' | 'report'; comments?: SquareComment[]} | null;

export function PostFeed({ctx, onProfile, composerRef}: {ctx: AppCtx; onProfile: (id: string) => void; composerRef?: RefObject<HTMLTextAreaElement | null>}) {
  const {t} = useI18n();
  const {api, busy, run, notify, me} = ctx;
  const [posts, setPosts] = useState<SquarePost[]>([]), [next, setNext] = useState<number | null>(null), [loaded, setLoaded] = useState(false);
  const [body, setBody] = useState(''), [tags, setTags] = useState<string[]>([]), [files, setFiles] = useState<File[]>([]);
  const [video, setVideo] = useState<File | null>(null), [progress, setProgress] = useState<VideoProgress | null>(null);
  const [open, setOpen] = useState<Open>(null), [comment, setComment] = useState('');
  const patch = (id: number, change: Partial<SquarePost>) => setPosts(list => list.map(p => p.id === id ? {...p, ...change} : p));

  const fetchPosts = async (before?: number) => {
    const result = await api.request<{items: SquarePost[]; next_before: number | null}>('/square/posts' + (before ? '?before=' + before : ''));
    setPosts(list => before ? [...list, ...result.items] : result.items); setNext(result.next_before); setLoaded(true);
  };
  const load = (before?: number) => run(() => fetchPosts(before));
  useEffect(() => {
    let active = true;
    fetchPosts().catch(e => {if (active) notify(e instanceof Error ? e.message : t.genericError, true);});
    return () => {active = false;};
  }, []); // eslint-disable-line react-hooks/exhaustive-deps

  const publish = () => run(async () => {
    const pictures: string[] = [];
    let clip: string | undefined;
    try {
      if (video) clip = (await uploadVideo(api, video, t.videos, setProgress)).id;
      else for (const file of files) pictures.push((await uploadPicture(api, file, t.pictures.tooBig)).id);
    } finally {setProgress(null);}
    try {
      const result = await api.request<{post: SquarePost}>('/square/posts', 'POST',
        {body: body.trim(), tags, ...(pictures.length ? {pictures} : {}), ...(clip ? {video: clip} : {})});
      setPosts(list => [result.post, ...list]); setBody(''); setTags([]); setFiles([]); setVideo(null); notify(t.square.posted);
    } catch (error) {
      if (clip) void api.request(`/square/videos/${clip}`, 'DELETE', {}).catch(() => {});  // do not leave an unposted upload behind
      throw error;
    }
  });
  const like = (post: SquarePost) => run(async () => {
    const result = await api.request<{liked: boolean; likes: number}>(`/square/posts/${post.id}/like`, 'POST', {like: !post.liked});
    patch(post.id, result);
  });
  const remove = (post: SquarePost) => run(async () => {
    await api.request(`/square/posts/${post.id}`, 'DELETE', {});
    setPosts(list => list.filter(p => p.id !== post.id)); notify(t.square.deleted);
  });
  const showComments = (post: SquarePost) => open?.id === post.id && open.kind === 'comments' ? setOpen(null) : void run(async () => {
    const result = await api.request<{items: SquareComment[]}>(`/square/posts/${post.id}/comments`);
    setOpen({id: post.id, kind: 'comments', comments: result.items}); setComment('');
  });
  const addComment = (post: SquarePost) => run(async () => {
    const result = await api.request<{comment: SquareComment}>(`/square/posts/${post.id}/comments`, 'POST', {body: comment.trim()});
    setOpen(o => o && o.id === post.id ? {...o, comments: [...(o.comments || []), result.comment]} : o);
    patch(post.id, {comments: post.comments + 1}); setComment('');
  });
  const removeComment = (post: SquarePost, item: SquareComment) => run(async () => {
    await api.request(`/square/comments/${item.id}`, 'DELETE', {});
    setOpen(o => o ? {...o, comments: o.comments?.filter(c => c.id !== item.id)} : o);
    patch(post.id, {comments: Math.max(post.comments - 1, 0)});
  });
  const report = (post: SquarePost, form: HTMLFormElement) => run(async () => {
    const data = new FormData(form);
    await api.request(`/square/posts/${post.id}/report`, 'POST', {category: data.get('category'), details: data.get('details')});
    setOpen(null); notify(t.modal.reported);
  });
  const author = (person: SquarePost['author'], when: number) => <button className="post-author" onClick={() => onProfile(person.id)} aria-label={t.square.viewAuthor(person.nickname || '')}>
    <Bubble id={person.id} name={person.nickname} photo={person.photos?.[0]} size="small"/>
    <span><strong>{person.nickname}</strong><time className="small">{stamp(when)}</time></span>
  </button>;
  const myTags = me?.profile.interests || [];

  return <div className="square-feed">
    <form className="form-card composer" onSubmit={e => {e.preventDefault(); void publish();}}>
      <label className="field"><span>{t.square.composeLabel}</span>
        <textarea ref={composerRef} rows={3} maxLength={500} value={body} onChange={e => setBody(e.target.value)} placeholder={t.square.composePlaceholder}/>
      </label>
      {myTags.length > 0 && <div className="tags" role="group" aria-label={t.square.tagsLabel}>{myTags.map(tag => {
        const selected = tags.includes(tag);
        return <button type="button" key={tag} className={'tag ' + (selected ? 'selected' : '')} aria-pressed={selected} disabled={!selected && tags.length >= MAX_TAGS}
          onClick={() => setTags(selected ? tags.filter(x => x !== tag) : [...tags, tag])}>{tag}</button>;
      })}</div>}
      <div className="media-pickers">
        {!video && <PicturePicker files={files} onChange={setFiles} max={MAX_POST_PICTURES} disabled={busy}/>}
        {!files.length && <VideoPicker file={video} onChange={setVideo} disabled={busy}/>}
      </div>
      {files.length > 0 && <p className="small">{t.pictures.note}</p>}
      {video && <p className="small">{t.videos.note}</p>}
      {progress && <div className="upload-progress small" role="status">
        {progress.stage === 'uploading' ? t.videos.uploading(progress.percent) : t.videos.processing}
        {progress.stage === 'uploading' ? <progress max={100} value={progress.percent}/> : <progress/>}
      </div>}
      <div className="composer-foot"><span className="small">{t.square.composeNote}</span>
        <button className="primary" type="submit" disabled={busy || (!body.trim() && !files.length && !video)}>{t.square.post}</button></div>
    </form>
    {posts.map(post => <article className="post" key={post.id} aria-label={t.square.postBy(post.author.nickname || '')}>
      {author(post.author, post.created_at)}
      {post.body && <p className="post-body">{post.body}</p>}
      <PictureGrid pictures={post.pictures || []} label={t.square.postPictures}/>
      {post.video && <VideoPlayer video={post.video} label={t.videos.postVideo}/>}
      {post.tags.length > 0 && <div className="tags">{post.tags.map(tag => <span className="tag rare" key={tag}>{tag}</span>)}</div>}
      <div className="post-actions">
        <button className={'outline ' + (post.liked ? 'on' : '')} aria-pressed={post.liked} disabled={busy} onClick={() => void like(post)}>{post.liked ? '♥' : '♡'} {post.likes}<span className="sr"> {t.square.likes}</span></button>
        <button className="outline" disabled={busy} aria-expanded={open?.id === post.id && open.kind === 'comments'} onClick={() => showComments(post)}>{t.square.comments(post.comments)}</button>
        {post.mine ? <button className="outline" disabled={busy} onClick={() => void remove(post)}>{t.square.delete}</button>
          : <button className="outline" disabled={busy} onClick={() => setOpen(open?.id === post.id && open.kind === 'report' ? null : {id: post.id, kind: 'report'})}>{t.square.report}</button>}
      </div>
      {open?.id === post.id && open.kind === 'comments' && <div className="post-comments">
        {open.comments?.map(item => <div className="comment" key={item.id}>
          {author(item.author, item.created_at)}
          <p>{item.body}</p>
          {item.mine && <button className="outline" disabled={busy} onClick={() => void removeComment(post, item)}>{t.square.delete}</button>}
        </div>)}
        {!open.comments?.length && <p className="small">{t.square.noComments}</p>}
        <form className="chat-compose" onSubmit={e => {e.preventDefault(); void addComment(post);}}>
          <input aria-label={t.square.commentLabel} placeholder={t.square.commentPlaceholder} maxLength={300} value={comment} onChange={e => setComment(e.target.value)} autoComplete="off"/>
          <button className="primary" type="submit" disabled={busy || !comment.trim()}>{t.square.send}</button>
        </form>
      </div>}
      {open?.id === post.id && open.kind === 'report' && <form className="post-comments" onSubmit={e => {e.preventDefault(); void report(post, e.currentTarget);}}>
        <label className="field"><span>{t.modal.reason}</span>
          <select name="category">{Object.entries(t.modal.reasons).map(([value, text]) => <option value={value} key={value}>{text}</option>)}</select></label>
        <label className="field"><span>{t.modal.details}</span><textarea name="details" maxLength={1000}/></label>
        <button className="primary" type="submit" disabled={busy}>{t.modal.submit}</button>
      </form>}
    </article>)}
    {loaded && !posts.length && <section className="empty-state"><span>◍</span><h2>{t.square.emptyTitle}</h2><p>{t.square.emptyText}</p></section>}
    {next && <button className="outline" disabled={busy} onClick={() => void load(next)}>{t.discover.more}</button>}
  </div>;
}
