/**
 * @name Sync-back copies through a destination symlink
 * @description Sync-back copies into a host destination without rejecting a destination symlink; follow_symlinks=False does not protect the destination.
 * @kind problem
 * @problem.severity error
 * @id py/fabriek-c2-sync-back-copy-through-destination
 * @tags security
 */

import python

from Call call, Function function, Keyword keyword
where
  call.getFunc().(Attribute).getName() = "copy2" and
  call.getFunc().(Attribute).getObject().(Name).getId() = "shutil" and
  call.getScope() = function and
  function.getName() = "sync_back" and
  keyword = call.getAKeyword() and
  keyword.getArg() = "follow_symlinks" and
  keyword.getValue().toString() = "False" and
  not exists(Call guard |
    guard.getScope() = function and
    guard.getFunc().(Attribute).getName() = "is_symlink"
  )
select call,
  "Sync-back copy2 can follow a destination symlink and overwrite its outside target."
