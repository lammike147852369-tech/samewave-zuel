import {render, screen, waitFor, fireEvent} from '@testing-library/react';
import userEvent from '@testing-library/user-event';
import {afterEach, beforeEach, expect, it, vi} from 'vitest';
import CampusPage from '../app/page';
import {ApiError, CampusApi, Me} from '../lib/api';
const original:Me={user_information_exists:true,user:{id:'test-user',email:'student@example.test',campus:'unm'},profile:{nickname:'小林',age:21,interests:['观鸟']},private:{student_id:'TEST1',whatsapp:'+60123456789',instagram:'student_test'},version:1,visibility:'draft',verification:{status:'approved',expires:4102444800},media:[],csrf:'session-test'};
let loggedIn=false, conflict=false;
let stored:Me;
const request=vi.spyOn(CampusApi.prototype,'request');
beforeEach(()=>{
  loggedIn=false;conflict=false;stored=structuredClone(original);request.mockReset();
  request.mockImplementation(async(path,method='GET',data)=>{
    if(path==='/config')return {development:true,mail_mode:'development',minimum_age:null,verification_policy_configured:false,django_csrf:'test'};
    if(path==='/auth/login'){loggedIn=true;return {csrf:'session-test'};}
    if(path==='/auth/logout'){loggedIn=false;return {};}
    if(path==='/me'&&method==='GET'){if(!loggedIn)throw new ApiError('请先登录',401);return stored;}
    if(path==='/me/user-information'){if(conflict)throw new ApiError('资料已在其他页面修改，请重新加载后编辑。',409);stored={...stored,...data as object,version:2};return stored;}
    if(path==='/media/upload-intents')return {id:'photo-test'};
    if(path==='/media/photo-test/complete'){stored={...stored,media:[{id:'photo-test',kind:'photo',status:'approved'}]};return {};}
    if(path==='/me/profile/publish')throw new ApiError('年龄准入规则尚待确认，发布暂未启用。',503);
    throw new Error('Unexpected API request: '+path);
  });
});
afterEach(()=>vi.clearAllMocks());
it('requires student-ID and password login',async()=>{
  const user=userEvent.setup();render(<CampusPage/>);
  expect(await screen.findByText('用学生 ID 开始')).toBeVisible();
  await user.type(screen.getByLabelText('学生 ID'),'TEST1');
  await user.type(screen.getByLabelText('密码'),'test-pass-1');
  await user.click(screen.getByRole('button',{name:'登录 →'}));
  expect(await screen.findByRole('button',{name:/编辑资料/})).toBeVisible();
  expect(screen.getByRole('heading',{name:/小林/,level:2})).toBeVisible();
  expect(request).toHaveBeenCalledWith('/auth/login','POST',{student_id:'TEST1',password:'test-pass-1'});
});
it('edits and saves real profile fields while preview excludes private values',async()=>{
  loggedIn=true;const user=userEvent.setup();render(<CampusPage/>);
  const preview=(await screen.findByText('仅本人可见的资料预览')).closest('article');
  expect(preview).not.toHaveTextContent('TEST1');expect(preview).not.toHaveTextContent('+60123456789');
  await user.click(screen.getByRole('button',{name:/编辑资料/}));
  const name=await screen.findByLabelText('昵称');await user.clear(name);await user.type(name,'新昵称');
  await user.click(screen.getAllByRole('button',{name:'保存资料 ✓'})[0]);
  expect(await screen.findByText(/资料已保存到服务器/)).toBeVisible();
  expect(request).toHaveBeenCalledWith('/me/user-information','PATCH',expect.objectContaining({version:1,profile:expect.objectContaining({nickname:'新昵称',interests:['观鸟']}),private:original.private}));
  expect(await screen.findByRole('button',{name:/编辑资料/})).toBeVisible();
  expect(screen.getByRole('heading',{name:/新昵称/,level:2})).toBeVisible();
});
it('keeps edits when the server reports a conflict and shows policy failures',async()=>{
  loggedIn=true;conflict=true;const user=userEvent.setup();render(<CampusPage/>);
  await user.click(await screen.findByRole('button',{name:/编辑资料/}));
  const name=await screen.findByLabelText('昵称');await user.clear(name);await user.type(name,'未保存的新昵称');
  await user.click(screen.getAllByRole('button',{name:'保存资料 ✓'})[0]);
  expect(await screen.findByRole('alert')).toHaveTextContent('资料已在其他页面修改');
  expect(name).toHaveValue('未保存的新昵称');
  await user.click(screen.getByRole('button',{name:'保存并发布资料'}));
  expect(await screen.findByRole('alert')).toHaveTextContent('资料已在其他页面修改');
});
it('uploads a photo from the homepage, then clears it on logout',async()=>{
  loggedIn=true;const user=userEvent.setup();render(<CampusPage/>);
  await screen.findByRole('button',{name:/编辑资料/});
  const file=new File(['test-photo'],'photo.png',{type:'image/png'});
  fireEvent.change(screen.getByLabelText('上传生活照片'),{target:{files:[file]}});
  await waitFor(()=>expect(screen.getByText(/照片已上传并生效/)).toBeVisible());
  expect(screen.getByAltText('我的生活照片')).toBeVisible();
  await user.click(screen.getByRole('button',{name:'退出登录'}));
  expect(await screen.findByText('用学生 ID 开始')).toBeVisible();
  expect(screen.queryByAltText('我的生活照片')).not.toBeInTheDocument();
});
it('shows server policy errors when publishing is not allowed yet',async()=>{
  loggedIn=true;const user=userEvent.setup();render(<CampusPage/>);
  await screen.findByRole('button',{name:/编辑资料/});
  await user.click(screen.getByRole('button',{name:'发布资料'}));
  expect(await screen.findByRole('alert')).toHaveTextContent('发布暂未启用');
});
it('allows canceling account deletion with Escape without sending a deletion request',async()=>{
  loggedIn=true;const user=userEvent.setup();render(<CampusPage/>);
  await screen.findByRole('button',{name:/编辑资料/});
  const open=screen.getByRole('button',{name:'申请注销账号'});await user.click(open);
  expect(screen.getByRole('dialog',{name:'确认注销'})).toHaveFocus();
  await user.keyboard('{Escape}');
  expect(screen.queryByRole('dialog')).not.toBeInTheDocument();expect(open).toHaveFocus();
  expect(request).not.toHaveBeenCalledWith('/me','DELETE',{});
});
it('creates the native user-information record on the first profile save',async()=>{
  loggedIn=true;stored={...structuredClone(original),user_information_exists:false};
  const user=userEvent.setup();render(<CampusPage/>);
  await user.click(await screen.findByRole('button',{name:'改用传统表单填写'}));
  await screen.findByLabelText('昵称');
  await user.click(screen.getAllByRole('button',{name:'保存资料 ✓'})[0]);
  expect(await screen.findByText(/资料已保存到服务器/)).toBeVisible();
  expect(request).toHaveBeenCalledWith('/me/user-information','POST',expect.objectContaining({version:1,private:original.private}));
});
