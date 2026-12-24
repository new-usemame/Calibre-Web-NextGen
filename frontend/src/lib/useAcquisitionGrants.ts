import { useMutation, useQuery, useQueryClient } from '@tanstack/react-query';
import { getAcquisitionGrants, setAcquisitionGrant } from './acquisition';
import { useMe } from './queries';

/** Who may use Book sources. The Book sources page and each account's card under
 *  User administration change the same setting, so they share its reads and writes.
 *
 *  The endpoint answers 404 while the feature is off: pass `enabled` once it is on. */
export function useAcquisitionGrants(enabled: boolean) {
  return useQuery({
    queryKey: ['acquisition', 'admin', 'grants'],
    queryFn: getAcquisitionGrants,
    enabled,
  });
}

export function useSetAcquisitionGrant() {
  const queryClient = useQueryClient();
  const { data: me } = useMe();
  return useMutation({
    mutationFn: (variables: { id: number; access: boolean; auto_approve: boolean }) =>
      setAcquisitionGrant(variables.id, {
        access: variables.access,
        // Auto-approve cannot outlive access; the server rejects that combination.
        auto_approve: variables.access && variables.auto_approve,
      }),
    onSettled: () => queryClient.invalidateQueries({ queryKey: ['acquisition', 'admin', 'grants'] }),
    onSuccess: (_result, variables) => {
      // An administrator granting themselves access changes their own nav gate.
      // /me is what decides whether "Find books" is there at all, so without
      // this they would not see the entry until a reload.
      if (me && variables.id === me.id) {
        void queryClient.invalidateQueries({ queryKey: ['me'] });
        void queryClient.invalidateQueries({ queryKey: ['acquisition', 'bootstrap'] });
      }
    },
  });
}
